#!/bin/zsh
# Publish a notarised MeedyaMuxer DMG as a GitHub release, in the channel its source branch decides (D-175, D-176).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Usage: publish_release.zsh --dmg FILE.dmg --notes FILE.md --commit SHA --checks-passed [--dry-run]
#          [--sha256 FILE] [--record FILE] [--branch NAME] [--repo DIR] [--github OWNER/NAME]
#
# CHANNEL (from the branch the source commit is on):
#   main                              full public release (not a pre-release, marked latest)   tag v<version>-build<N>
#   alpha                             pre-release                                              tag v<version>-build<N>-alpha
#   beta                              pre-release                                              tag v<version>-build<N>-beta
#   release-candidate                 pre-release                                              tag v<version>-build<N>-rc
#   any other working branch          pre-release (D-134)                                      tag v<version>-build<N>
# The branch is, in this order: --branch NAME if given; the branch checked out in --repo when its HEAD is the commit;
# otherwise the one origin branch whose tip is the commit. If that leaves more than one branch, or none, the script
# refuses and asks for --branch. It never guesses a full release.
#
# REFUSES unless: the DMG's name carries a version and build; the .sha256 file matches the DMG; the build's own record
# says BOTH the app and the DMG are notarised and stapled (a NOT NOTARISED record is never published, D-134, D-135);
# the DMG passes `stapler validate`; the working tree of --repo is clean; the commit is on origin (pushed); the commit's
# BuildApp.command carries the same version and build as the DMG; the notes file is not empty and names the commit;
# the tag does not already exist; and --checks-passed was given (you say the build's checks passed).
#
# UPLOADS only the DMG and its .sha256 file (A17, D-135): never the ZIP, never the notarisation record.
# --dry-run does every check, prints the exact gh command and creates nothing. After a real publish the DMG asset is
# downloaded again into a new folder and its SHA-256 compared with the .sha256 file.
# gh uses its own saved sign-in; this script never reads, prints or stores a token or a password.
#
# TEST SWITCHES (tests only): MEEDYA_PUBLISH_GH names the gh program to run (a stand-in); MEEDYA_PUBLISH_TEST_SKIP_APPLE=1
# skips `stapler validate`, and is refused unless --dry-run or MEEDYA_PUBLISH_GH is set (a stand-in, never the real gh).
# Exit status: 0 published (or dry run complete), 1 refused or failed, 2 wrong use.

# How it fits: BuildApp.command builds and notarises the DMG; this script is the separate, deliberate step that uploads it. It is
# a gate: every check below must pass before the one `gh release create` call, and each failure goes through `refuse`, which
# prints the reason and exits 1 so nothing is created. The checks are in numbered sections 1 to 7 further down. Tests drive it
# with a stand-in `gh` (MEEDYA_PUBLISH_GH). gh is the GitHub command-line tool; its manual has no entry in
# docs/code-reference-links.md, so no link is given.
# -e: stop at the first failing command; -u: using an unset variable is an error, so a typo cannot silently become an empty string.
set -eu
# pipefail: a pipeline fails if any command in it fails, not only the last one.
setopt pipefail

# The one-line help text, shown when the arguments are wrong (and used as the error message of the ${2:?...} checks below).
usage="Usage: publish_release.zsh --dmg FILE.dmg --notes FILE --commit SHA --checks-passed [--dry-run] [--sha256 FILE] [--record FILE] [--branch NAME] [--repo DIR] [--github OWNER/NAME]"
# Defaults for every option: empty means "not given". The GitHub repository defaults to the project's own.
dmg=""; notes=""; commit=""; sumfile=""; record=""; branch=""; repo=""; github="MeedyaSuite/MacRemuxHelper"
# dry: --dry-run was given; checks: --checks-passed was given.
dry=false; checks=false
# Read the command line one option at a time: $# is the number of arguments left.
while (( $# )); do
    # Look at the first argument; each arm below handles one option and shifts it (and its value) away.
    case "$1" in
        # --dmg FILE: ${2:?$usage} stops with the usage text if the value is missing; shift 2 drops the option and its value.
        --dmg) dmg=${2:?$usage}; shift 2 ;;
        # --notes FILE: the release notes text.
        --notes) notes=${2:?$usage}; shift 2 ;;
        # --commit SHA: the source commit the build was made from.
        --commit) commit=${2:?$usage}; shift 2 ;;
        # --sha256 FILE: the checksum file (default found later).
        --sha256) sumfile=${2:?$usage}; shift 2 ;;
        # --record FILE: the build's notarisation record (default found later).
        --record) record=${2:?$usage}; shift 2 ;;
        # --branch NAME: say which branch decides the channel.
        --branch) branch=${2:?$usage}; shift 2 ;;
        # --repo DIR: the working copy to check (default found below).
        --repo) repo=${2:?$usage}; shift 2 ;;
        # --github OWNER/NAME: the GitHub repository to publish to.
        --github) github=${2:?$usage}; shift 2 ;;
        # --checks-passed is a flag with no value: you are stating that the build's checks passed.
        --checks-passed) checks=true; shift ;;
        # --dry-run is a flag with no value: do every check but create nothing.
        --dry-run) dry=true; shift ;;
        # Anything else is a wrong use: print the help to standard error (-u2) and exit 2.
        *) print -u2 "$usage"; exit 2 ;;
    esac
done
# The three required options must all be present; otherwise show the help and exit 2.
[[ -n "$dmg" && -n "$notes" && -n "$commit" ]] || { print -u2 "$usage"; exit 2; }
# Default --repo to the repository that holds this script: ${0:A:h:h} is the script's absolute path, then its folder (tools), then that folder's parent.
[[ -n "$repo" ]] || repo=${0:A:h:h}

# Print "REFUSED: <reason>" to standard error and exit 1; every failed check calls this.
refuse() { print -u2 "REFUSED: $*"; exit 1; }
# The gh program: the real one, or a stand-in named by MEEDYA_PUBLISH_GH in tests.
gh_bin=${MEEDYA_PUBLISH_GH:-gh}
# Run git inside the chosen repository whatever the current folder is (-C), using the system git.
git_() { /usr/bin/git -C "$repo" "$@"; }

# The test switch that skips Apple's stapler check may only be used with a dry run or a stand-in gh, so it can never skip the check on a real publish.
if [[ "${MEEDYA_PUBLISH_TEST_SKIP_APPLE:-}" == 1 && "$dry" != true && -z "${MEEDYA_PUBLISH_GH:-}" ]]; then
    # Refuse and say why.
    refuse "the test switch MEEDYA_PUBLISH_TEST_SKIP_APPLE is for tests only"
fi
# The caller must state that the build's checks passed; the script does not run them (D-134).
[[ "$checks" == true ]] || refuse "say that the build's checks passed by giving --checks-passed (D-134); nothing was published"
# The DMG must exist as a file.
[[ -f "$dmg" ]] || refuse "no DMG at $dmg"
# The notes file must exist and not be empty (-s means "exists and has a size").
[[ -s "$notes" ]] || refuse "the notes file is missing or empty: $notes"
# Make the DMG path absolute (:A), take its file name (:t) and its folder (:h).
dmg=${dmg:A}; dmg_name=${dmg:t}; dir=${dmg:h}

# 1. Version and build from the DMG's name.
# 1. Version and build from the DMG's name.
# The name must match MeedyaMuxer-<x.y.z>-build<N>-macOS-<arch>.dmg (A17); zsh's =~ fills the $match array with the bracketed parts.
if [[ "$dmg_name" =~ '^MeedyaMuxer-([0-9]+\.[0-9]+\.[0-9]+)-build([0-9]+)-macOS-[A-Za-z0-9_]+\.dmg$' ]]; then
    # version is the first group, build the second.
    version=$match[1]; build=$match[2]
else
    # A DMG with any other name is refused: the tag is made from the name, so a wrong name would make a wrong tag.
    refuse "the DMG is not named MeedyaMuxer-<version>-build<N>-macOS-<arch>.dmg: $dmg_name"
fi

# 2. Checksum file.
# 2. Checksum file.
# By default the checksum file sits beside the DMG as <dmg>.sha256.
[[ -n "$sumfile" ]] || sumfile="$dmg.sha256"
# It must exist.
[[ -f "$sumfile" ]] || refuse "no .sha256 file at $sumfile"
# Make it absolute.
sumfile=${sumfile:A}
# The expected SHA-256 is the first word of the file (shasum format: digest, then name).
want=$(/usr/bin/awk '{ print $1 }' "$sumfile")
# The actual SHA-256 of the DMG, computed now.
have=$(/usr/bin/shasum -a 256 "$dmg" | /usr/bin/awk '{ print $1 }')
# Both must be non-empty and equal, so a changed or damaged DMG is never uploaded.
[[ -n "$want" && "$want" == "$have" ]] || refuse "the .sha256 file does not match the DMG (file says $want, DMG is $have)"

# 3. The build's own record must say the app and the DMG are notarised.
# 3. The build's own record must say the app and the DMG are notarised.
# If no record file was named, find it by the build's naming convention.
if [[ -z "$record" ]]; then
    # Take the architecture from the DMG name: drop .dmg, then everything up to and including -macOS-.
    arch=${dmg_name%.dmg}; arch=${arch##*-macOS-}
    # The record sits beside the DMG as MeedyaMuxer-macOS-<arch>-notarisation.txt. It stays on the build machine and is never uploaded (A17).
    record="$dir/MeedyaMuxer-macOS-$arch-notarisation.txt"
fi
# Without the record the DMG cannot be shown to be notarised.
[[ -f "$record" ]] || refuse "no notarisation record at $record, so the DMG cannot be shown to be notarised"
# The exact status sentence BuildApp.command writes for a successful notarisation.
ok="Accepted, stapled and checked by Gatekeeper"
# The record must have a line saying the app was notarised (grep -x whole line, -F plain text, -q no output).
/usr/bin/grep -qxF "Notarisation status: $ok" "$record" || refuse "the build's record does not say the APP is notarised ($record)"
# And a line saying the DMG was notarised.
/usr/bin/grep -qxF "DMG notarisation status: $ok" "$record" || refuse "the build's record does not say the DMG is notarised ($record)"
# And the record must be for this very DMG, not another build's.
/usr/bin/grep -qxF "DMG: $dmg_name" "$record" || refuse "the build's record is for a different DMG than $dmg_name"
# Any "NOT NOTARISED" text anywhere in the record blocks the release.
/usr/bin/grep -q 'NOT NOTARISED' "$record" && refuse "the record says NOT NOTARISED somewhere ($record)"
# Ask Apple's stapler whether the notarisation ticket is attached to the DMG, unless the test switch skips it.
if [[ "${MEEDYA_PUBLISH_TEST_SKIP_APPLE:-}" != 1 ]]; then
    # Output is discarded; only the result matters.
    /usr/bin/xcrun stapler validate "$dmg" >/dev/null 2>&1 || refuse "stapler validate does not accept the DMG"
fi

# 4. The commit: exists, working tree clean, pushed, matches the version.
# 4. The commit: exists, working tree clean, pushed, matches the version.
# The folder must be a Git repository.
git_ rev-parse --git-dir >/dev/null 2>&1 || refuse "$repo is not a Git repository"
# Resolve --commit to its full 40-character hash (^{commit} makes sure it names a commit).
full=$(git_ rev-parse --verify "$commit^{commit}" 2>/dev/null) || refuse "no such commit: $commit"
# No uncommitted or untracked changes, so the commit is what was built.
[[ -z "$(git_ status --porcelain)" ]] || refuse "the working tree of $repo has uncommitted or untracked changes"
# Refresh what is known of origin so the next check is current.
git_ fetch --quiet origin 2>/dev/null || refuse "cannot reach origin to check the commit is pushed"
# The commit must be reachable from at least one origin branch, so the tag will point at something others can fetch.
[[ -n "$(git_ branch -r --contains "$full" 2>/dev/null | /usr/bin/grep -v 'origin/HEAD')" ]] || refuse "commit $full is not on origin (push it first)"
# Read BuildApp.command as it was at that commit.
plist=$(git_ show "$full:BuildApp.command" 2>/dev/null) || refuse "the commit has no BuildApp.command to check the version against"
# It must carry the same build number as the DMG: the app_build= line (older commits: the CFBundleVersion line it writes).
{ print -r -- "$plist" | /usr/bin/grep -qxF "app_build=$build" || print -r -- "$plist" | /usr/bin/grep -qF "<key>CFBundleVersion</key><string>$build</string>"; } || refuse "the commit's BuildApp.command is not build $build"
# And the same version as the DMG: the app_version= line (older commits: the CFBundleShortVersionString line).
{ print -r -- "$plist" | /usr/bin/grep -qxF "app_version=$version" || print -r -- "$plist" | /usr/bin/grep -qF "<key>CFBundleShortVersionString</key><string>$version</string>"; } || refuse "the commit's BuildApp.command is not version $version"
# The first 7 characters of the hash (zsh array slice [1,7]).
short=${full[1,7]}
# The release notes must name the commit, so a reader can tell what source built it.
/usr/bin/grep -qF -e "$short" "$notes" || refuse "the notes do not name the source commit ($short)"

# 5. Channel.
# 5. Channel.
# No --branch given: work it out.
if [[ -z "$branch" ]]; then
    # The branch checked out in the repository, if any (HEAD may be detached).
    head_branch=$(git_ symbolic-ref --quiet --short HEAD 2>/dev/null || true)
    # If that checked-out HEAD is the commit, its branch is the branch.
    if [[ -n "$head_branch" && "$(git_ rev-parse HEAD)" == "$full" ]]; then
        # Use it.
        branch=$head_branch
    else
        # Otherwise list the origin branches whose tip is exactly the commit (the awk keeps those whose object equals it, and not HEAD).
        tips=(${(f)"$(git_ for-each-ref --format='%(refname:strip=3) %(objectname)' refs/remotes/origin | /usr/bin/awk -v c="$full" '$2 == c && $1 != "HEAD" { print $1 }')"})
        # Exactly one such branch is needed; none or several means the script cannot decide and asks for --branch rather than guess a full release.
        (( ${#tips} == 1 )) || refuse "cannot tell which branch the commit is on (origin tips at it: ${tips:-none}); give --branch NAME"
        # Use the single branch found.
        branch=$tips[1]
    fi
fi
# The commit must be contained in the branch's origin tip.
git_ merge-base --is-ancestor "$full" "origin/$branch" 2>/dev/null || refuse "commit $short is not on origin/$branch"
# Choose the channel, tag, GitHub flag and title from the branch (see the table in the header).
case "$branch" in
    # main: a full public release, marked latest.
    main)              channel=main;      tag="v$version-build$build";        flag="--latest"; title="MeedyaMuxer $version (build $build)" ;;
    # alpha: a pre-release with an -alpha tag suffix.
    alpha)             channel=alpha;     tag="v$version-build$build-alpha";  flag="--prerelease"; title="MeedyaMuxer $version (build $build) - alpha pre-release" ;;
    # beta: a pre-release with a -beta suffix.
    beta)              channel=beta;      tag="v$version-build$build-beta";   flag="--prerelease"; title="MeedyaMuxer $version (build $build) - beta pre-release" ;;
    # release-candidate: a pre-release with an -rc suffix.
    release-candidate) channel=rc;        tag="v$version-build$build-rc";     flag="--prerelease"; title="MeedyaMuxer $version (build $build) - release candidate pre-release" ;;
    # Any other working branch: a pre-release with the plain tag (D-134).
    *)                 channel=working;   tag="v$version-build$build";        flag="--prerelease"; title="MeedyaMuxer $version (build $build) - pre-release" ;;
esac

# 6. The tag must not exist, here, on origin or as a release.
# 6. The tag must not exist, here, on origin or as a release.
# Not as a local tag.
[[ -z "$(git_ tag -l "$tag")" ]] || refuse "the tag $tag already exists in the repository; build the next build number"
# Not on origin.
[[ -z "$(git_ ls-remote --tags origin "refs/tags/$tag" 2>/dev/null)" ]] || refuse "the tag $tag already exists on origin; build the next build number"
# Not as a GitHub release.
if "$gh_bin" release view "$tag" -R "$github" >/dev/null 2>&1; then
    # Refuse with the reason.
    refuse "a release $tag already exists on $github; build the next build number"
fi

# The exact gh command, as an array so each argument stays one word: target the commit, set the pre-release or latest flag, title, notes file, and upload only the DMG and its checksum (A17).
cmd=("$gh_bin" release create "$tag" -R "$github" --target "$full" $flag --title "$title" --notes-file "${notes:A}" "$dmg" "$sumfile")
# Tell the person which channel was chosen.
print -r -- "Channel: $channel (branch $branch)"
# And the tag and full commit.
print -r -- "Tag: $tag   Source commit: $full"
# Print the command with each word shell-quoted (${(q-)...}) so it can be read and copied exactly.
print -r -- "Command: ${(q-)cmd[@]}"
# --dry-run: stop here, having created nothing.
if [[ "$dry" == true ]]; then
    # Say so.
    print -r -- "DRY RUN: nothing was created."
    # Success exit.
    exit 0
fi

# The one real action: create the release. If it fails, say how to check what state it is in.
"${cmd[@]}" || refuse "gh release create failed; check with: gh release view $tag -R $github"

# 7. Download the asset back and compare.
# 7. Download the asset back and compare.
# A new empty folder for the downloaded copy.
check=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/publish-check.XXXXXX")
# Download the published DMG into it. A failure here means the release exists but could not be checked, and the message says so.
"$gh_bin" release download "$tag" -R "$github" -p "$dmg_name" -D "$check" || refuse "published $tag but could not download the DMG back to check it (folder $check)"
# SHA-256 of the downloaded copy.
back=$(/usr/bin/shasum -a 256 "$check/$dmg_name" | /usr/bin/awk '{ print $1 }')
# It must equal the checksum of the file that was uploaded, or the upload was damaged.
[[ "$back" == "$want" ]] || refuse "published $tag but the downloaded DMG is $back, not $want (folder $check)"
# All good: say so.
print -r -- "Published $tag. The DMG downloaded back matches SHA-256 $want."
