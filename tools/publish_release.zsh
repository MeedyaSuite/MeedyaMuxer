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

set -eu
setopt pipefail

usage="Usage: publish_release.zsh --dmg FILE.dmg --notes FILE --commit SHA --checks-passed [--dry-run] [--sha256 FILE] [--record FILE] [--branch NAME] [--repo DIR] [--github OWNER/NAME]"
dmg=""; notes=""; commit=""; sumfile=""; record=""; branch=""; repo=""; github="MeedyaSuite/MacRemuxHelper"
dry=false; checks=false
while (( $# )); do
    case "$1" in
        --dmg) dmg=${2:?$usage}; shift 2 ;;
        --notes) notes=${2:?$usage}; shift 2 ;;
        --commit) commit=${2:?$usage}; shift 2 ;;
        --sha256) sumfile=${2:?$usage}; shift 2 ;;
        --record) record=${2:?$usage}; shift 2 ;;
        --branch) branch=${2:?$usage}; shift 2 ;;
        --repo) repo=${2:?$usage}; shift 2 ;;
        --github) github=${2:?$usage}; shift 2 ;;
        --checks-passed) checks=true; shift ;;
        --dry-run) dry=true; shift ;;
        *) print -u2 "$usage"; exit 2 ;;
    esac
done
[[ -n "$dmg" && -n "$notes" && -n "$commit" ]] || { print -u2 "$usage"; exit 2; }
[[ -n "$repo" ]] || repo=${0:A:h:h}

refuse() { print -u2 "REFUSED: $*"; exit 1; }
gh_bin=${MEEDYA_PUBLISH_GH:-gh}
git_() { /usr/bin/git -C "$repo" "$@"; }

if [[ "${MEEDYA_PUBLISH_TEST_SKIP_APPLE:-}" == 1 && "$dry" != true && -z "${MEEDYA_PUBLISH_GH:-}" ]]; then
    refuse "the test switch MEEDYA_PUBLISH_TEST_SKIP_APPLE is for tests only"
fi
[[ "$checks" == true ]] || refuse "say that the build's checks passed by giving --checks-passed (D-134); nothing was published"
[[ -f "$dmg" ]] || refuse "no DMG at $dmg"
[[ -s "$notes" ]] || refuse "the notes file is missing or empty: $notes"
dmg=${dmg:A}; dmg_name=${dmg:t}; dir=${dmg:h}

# 1. Version and build from the DMG's name.
if [[ "$dmg_name" =~ '^MeedyaMuxer-([0-9]+\.[0-9]+\.[0-9]+)-build([0-9]+)-macOS-[A-Za-z0-9_]+\.dmg$' ]]; then
    version=$match[1]; build=$match[2]
else
    refuse "the DMG is not named MeedyaMuxer-<version>-build<N>-macOS-<arch>.dmg: $dmg_name"
fi

# 2. Checksum file.
[[ -n "$sumfile" ]] || sumfile="$dmg.sha256"
[[ -f "$sumfile" ]] || refuse "no .sha256 file at $sumfile"
sumfile=${sumfile:A}
want=$(/usr/bin/awk '{ print $1 }' "$sumfile")
have=$(/usr/bin/shasum -a 256 "$dmg" | /usr/bin/awk '{ print $1 }')
[[ -n "$want" && "$want" == "$have" ]] || refuse "the .sha256 file does not match the DMG (file says $want, DMG is $have)"

# 3. The build's own record must say the app and the DMG are notarised.
if [[ -z "$record" ]]; then
    arch=${dmg_name%.dmg}; arch=${arch##*-macOS-}
    record="$dir/MeedyaMuxer-macOS-$arch-notarisation.txt"
fi
[[ -f "$record" ]] || refuse "no notarisation record at $record, so the DMG cannot be shown to be notarised"
ok="Accepted, stapled and checked by Gatekeeper"
/usr/bin/grep -qxF "Notarisation status: $ok" "$record" || refuse "the build's record does not say the APP is notarised ($record)"
/usr/bin/grep -qxF "DMG notarisation status: $ok" "$record" || refuse "the build's record does not say the DMG is notarised ($record)"
/usr/bin/grep -qxF "DMG: $dmg_name" "$record" || refuse "the build's record is for a different DMG than $dmg_name"
/usr/bin/grep -q 'NOT NOTARISED' "$record" && refuse "the record says NOT NOTARISED somewhere ($record)"
if [[ "${MEEDYA_PUBLISH_TEST_SKIP_APPLE:-}" != 1 ]]; then
    /usr/bin/xcrun stapler validate "$dmg" >/dev/null 2>&1 || refuse "stapler validate does not accept the DMG"
fi

# 4. The commit: exists, working tree clean, pushed, matches the version.
git_ rev-parse --git-dir >/dev/null 2>&1 || refuse "$repo is not a Git repository"
full=$(git_ rev-parse --verify "$commit^{commit}" 2>/dev/null) || refuse "no such commit: $commit"
[[ -z "$(git_ status --porcelain)" ]] || refuse "the working tree of $repo has uncommitted or untracked changes"
git_ fetch --quiet origin 2>/dev/null || refuse "cannot reach origin to check the commit is pushed"
[[ -n "$(git_ branch -r --contains "$full" 2>/dev/null | /usr/bin/grep -v 'origin/HEAD')" ]] || refuse "commit $full is not on origin (push it first)"
plist=$(git_ show "$full:BuildApp.command" 2>/dev/null) || refuse "the commit has no BuildApp.command to check the version against"
print -r -- "$plist" | /usr/bin/grep -qF "<key>CFBundleVersion</key><string>$build</string>" || refuse "the commit's BuildApp.command is not build $build"
print -r -- "$plist" | /usr/bin/grep -qF "<key>CFBundleShortVersionString</key><string>$version</string>" || refuse "the commit's BuildApp.command is not version $version"
short=${full[1,7]}
/usr/bin/grep -qF -e "$short" "$notes" || refuse "the notes do not name the source commit ($short)"

# 5. Channel.
if [[ -z "$branch" ]]; then
    head_branch=$(git_ symbolic-ref --quiet --short HEAD 2>/dev/null || true)
    if [[ -n "$head_branch" && "$(git_ rev-parse HEAD)" == "$full" ]]; then
        branch=$head_branch
    else
        tips=(${(f)"$(git_ for-each-ref --format='%(refname:strip=3) %(objectname)' refs/remotes/origin | /usr/bin/awk -v c="$full" '$2 == c && $1 != "HEAD" { print $1 }')"})
        (( ${#tips} == 1 )) || refuse "cannot tell which branch the commit is on (origin tips at it: ${tips:-none}); give --branch NAME"
        branch=$tips[1]
    fi
fi
git_ merge-base --is-ancestor "$full" "origin/$branch" 2>/dev/null || refuse "commit $short is not on origin/$branch"
case "$branch" in
    main)              channel=main;      tag="v$version-build$build";        flag="--latest"; title="MeedyaMuxer $version (build $build)" ;;
    alpha)             channel=alpha;     tag="v$version-build$build-alpha";  flag="--prerelease"; title="MeedyaMuxer $version (build $build) - alpha pre-release" ;;
    beta)              channel=beta;      tag="v$version-build$build-beta";   flag="--prerelease"; title="MeedyaMuxer $version (build $build) - beta pre-release" ;;
    release-candidate) channel=rc;        tag="v$version-build$build-rc";     flag="--prerelease"; title="MeedyaMuxer $version (build $build) - release candidate pre-release" ;;
    *)                 channel=working;   tag="v$version-build$build";        flag="--prerelease"; title="MeedyaMuxer $version (build $build) - pre-release" ;;
esac

# 6. The tag must not exist, here, on origin or as a release.
[[ -z "$(git_ tag -l "$tag")" ]] || refuse "the tag $tag already exists in the repository; build the next build number"
[[ -z "$(git_ ls-remote --tags origin "refs/tags/$tag" 2>/dev/null)" ]] || refuse "the tag $tag already exists on origin; build the next build number"
if "$gh_bin" release view "$tag" -R "$github" >/dev/null 2>&1; then
    refuse "a release $tag already exists on $github; build the next build number"
fi

cmd=("$gh_bin" release create "$tag" -R "$github" --target "$full" $flag --title "$title" --notes-file "${notes:A}" "$dmg" "$sumfile")
print -r -- "Channel: $channel (branch $branch)"
print -r -- "Tag: $tag   Source commit: $full"
print -r -- "Command: ${(q-)cmd[@]}"
if [[ "$dry" == true ]]; then
    print -r -- "DRY RUN: nothing was created."
    exit 0
fi

"${cmd[@]}" || refuse "gh release create failed; check with: gh release view $tag -R $github"

# 7. Download the asset back and compare.
check=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/publish-check.XXXXXX")
"$gh_bin" release download "$tag" -R "$github" -p "$dmg_name" -D "$check" || refuse "published $tag but could not download the DMG back to check it (folder $check)"
back=$(/usr/bin/shasum -a 256 "$check/$dmg_name" | /usr/bin/awk '{ print $1 }')
[[ "$back" == "$want" ]] || refuse "published $tag but the downloaded DMG is $back, not $want (folder $check)"
print -r -- "Published $tag. The DMG downloaded back matches SHA-256 $want."
