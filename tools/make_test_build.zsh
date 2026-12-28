#!/bin/zsh
# Make the notarised internal test build, normal app and private Plus copy, and place both in build/test/ (D-383, #563).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Usage: tools/make_test_build.zsh [--dry-run]
#
# Run it from a clean checkout (the one that contains this script). It (0) checks the notarisation profile, (1) runs
# ./BuildApp.command --release, (2) re-signs a scratch copy of the private Plus app with a secure timestamp, (3) notarises
# that copy, (4) checks both apps, (5) puts the two apps in <main checkout>/build/test/ as MeedyaMuxer.app and
# MeedyaMuxerPlus.app. It never publishes, uploads, tags or merges anything and never touches /Applications. The Plus copy
# is private and is never published (D-333). --dry-run prints every step and the exact commands and runs none of them.
# It never reads, prints, asks for or stores a password: Apple's notarytool keeps those in the keychain profile.
#
# Tool folders for MEEDYA_MEDIAINFO_BUILD, MEEDYA_IAMFDEC_BUILD and MEEDYA_FDK_BUILD come from the environment, or default
# to folders under the MAIN checkout's build/tool-builds/ (mi79, iamfdec-out, fdk). MEEDYA_MKVTOOLNIX_BUILD is passed on
# only when set; otherwise BuildApp.command uses the official MKVToolNix app. MEEDYA_SIGN_IDENTITY overrides the
# Developer ID Application identity. Tests put stand-ins for Apple's tools in the folder named by MEEDYA_TOOL_DIR.

# Shell options (https://zsh.sourceforge.io/Doc/Release/Options.html): -e stops the script at the first command that
# fails (except where a command is followed by `|| true` or tested by `if`), and -u makes an unset variable an error.
set -eu
# A pipeline fails if any command in it fails, not only the last one.
setopt pipefail

# Apple Developer team ID of MWBM Partners LTD (not a secret); it appears only in the advice printed when the profile is missing.
team_id=Y5XK559SV9
# Name of the keychain profile that notarytool uses (machine-wide rule A16). MEEDYA_NOTARY_PROFILE overrides it.
profile=${MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary}
# Becomes true with --dry-run: print the plan and the commands, run nothing.
dry=false
# Read the options: (( $# )) is true while arguments remain.
while (( $# )); do
    # Look at the next argument.
    case "$1" in
        # --dry-run only sets the flag.
        --dry-run) dry=true; shift ;;
        # Anything else is a usage error: say so on standard error and exit with status 2.
        *) print -u2 "Usage: make_test_build.zsh [--dry-run]"; exit 2 ;;
    esac
done

# The checkout that contains this script (${0:A:h} is the script's folder made absolute; :h drops the last part again).
repo=${${0:A:h}:h}
# Apple's tools, or the test stand-ins: tool NAME DEFAULT prints the stand-in path when MEEDYA_TOOL_DIR is set, else DEFAULT.
tool() {
    # With a test folder set, use the stand-in of that name.
    if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then print -r -- "$MEEDYA_TOOL_DIR/$1"; else print -r -- "$2"; fi
}
# The programs this script calls.
xcrun=$(tool xcrun /usr/bin/xcrun)
# codesign signs and checks code signatures.
codesign=$(tool codesign /usr/bin/codesign)
# spctl asks Gatekeeper whether it would open an app.
spctl=$(tool spctl /usr/sbin/spctl)
# security lists the signing identities in the keychain.
security=$(tool security /usr/bin/security)
# ditto copies app folders without losing signatures, ticket files or extended attributes.
ditto=$(tool ditto /usr/bin/ditto)
# hdiutil mounts and detaches the DMG.
hdiutil=$(tool hdiutil /usr/bin/hdiutil)
# file tells Mach-O programs from other files.
file=$(tool file /usr/bin/file)
# The version and build number are read from Info.plist with PlistBuddy.
plistbuddy=/usr/libexec/PlistBuddy

# Print a step heading, so a reader of the log can see where the run is.
step() {
    # A blank line first, then the numbered heading.
    print -r -- ""; print -r -- "== $1"
}
# Run a command, or in a dry run only print it quoted exactly as it would be run. (q-) quotes each word so spaces and & show.
run() {
    # Dry run: show the command and do nothing.
    if [[ "$dry" == true ]]; then
        # ${(j: :)...} joins the quoted words with spaces.
        print -r -- "   would run: ${(j: :)${(q-)@}}"
    # Real run: run it.
    else
        # Run it for real.
        "$@"
    fi
}
# Stop the whole script with a message on standard error.
die() {
    # The message, then exit status 1.
    print -u2 -r -- "make_test_build: $1"; exit 1
}

# The main checkout is the one whose .git folder all worktrees share; build/test/ and build/tool-builds/ live there.
common=$(/usr/bin/git -C "$repo" rev-parse --path-format=absolute --git-common-dir)
# Its folder is the parent of the shared .git folder.
main=${common:h}
# Where the finished apps are placed.
test_dir="$main/build/test"
# Default folders of the built tools, used when the environment does not name one.
tool_builds="$main/build/tool-builds"
# MediaInfo: from the environment or the documented default.
export MEEDYA_MEDIAINFO_BUILD=${MEEDYA_MEDIAINFO_BUILD:-$tool_builds/mi79}
# The IAMF reference decoder.
export MEEDYA_IAMFDEC_BUILD=${MEEDYA_IAMFDEC_BUILD:-$tool_builds/iamfdec-out}
# The FDK encoder, which only the private Plus copy contains (D-333).
# An MEEDYA_FDK_BUILD already set in the environment is used as it is; only when it is unset does the full Plus build folder become the default.
export MEEDYA_FDK_BUILD=${MEEDYA_FDK_BUILD:-$tool_builds/plus-ffmpeg-full}
# The environment words passed to the build; MKVToolNix only when the owner set it.
build_env=("MEEDYA_MEDIAINFO_BUILD=$MEEDYA_MEDIAINFO_BUILD" "MEEDYA_IAMFDEC_BUILD=$MEEDYA_IAMFDEC_BUILD" "MEEDYA_FDK_BUILD=$MEEDYA_FDK_BUILD")
# Add MKVToolNix when it is set and not empty.
if [[ -n "${MEEDYA_MKVTOOLNIX_BUILD:-}" ]]; then build_env+=("MEEDYA_MKVTOOLNIX_BUILD=$MEEDYA_MKVTOOLNIX_BUILD"); fi
# The app's own LGPL FFmpeg (D-432): passed on when set; BuildApp.command builds without it and says so otherwise.
if [[ -n "${MEEDYA_FFMPEG_LGPL_BUILD:-}" ]]; then build_env+=("MEEDYA_FFMPEG_LGPL_BUILD=$MEEDYA_FFMPEG_LGPL_BUILD"); fi
# The analysis-summary helper program (#566), passed on only when set.
if [[ -n "${MEEDYA_ANALYSIS_HELPER_BUILD:-}" ]]; then build_env+=("MEEDYA_ANALYSIS_HELPER_BUILD=$MEEDYA_ANALYSIS_HELPER_BUILD"); fi
# Where BuildApp.command --release writes the apps and the DMG in this checkout.
release_dir="$repo/build/release"
# The normal app it makes.
normal_app="$release_dir/MeedyaMuxer.app"
# The private Plus app it makes (D-333).
plus_app="$release_dir/MeedyaMuxerPlus/MeedyaMuxer.app"

# Say what this run is.
print -r -- "MeedyaMuxer notarised internal test build (D-383). Checkout: $repo"
# Say where the results go.
print -r -- "Main checkout: $main   Result folder: $test_dir"
# Say it is a dry run, when it is.
if [[ "$dry" == true ]]; then print -r -- "DRY RUN: nothing below is run, built, signed, notarised or copied."; fi

# The result folder must be inside the main checkout's build/ and never /Applications.
case "$test_dir" in
    # Anything under /Applications is refused.
    /Applications*) die "the result folder is under /Applications; refusing." ;;
esac

# Step 0: the checkout and the notarisation profile are checked before anything long runs.
step "0. Checks before building"
# The checkout must be clean, so the build is of committed work.
dirty=$(/usr/bin/git -C "$repo" status --porcelain)
# A dirty checkout stops a real run and only warns in a dry run.
if [[ -n "$dirty" ]]; then
    # Dry run: warn.
    if [[ "$dry" == true ]]; then print -r -- "   WARNING: the checkout has uncommitted changes; a real run would stop."
    # Real run: stop.
    else die "the checkout is not clean (git status --porcelain shows changes). Commit or set them aside first."; fi
# Clean: say so.
else
    # Say the checkout is clean.
    print -r -- "   The checkout is clean."
fi
# The private Plus FFmpeg folder must be complete BEFORE anything is built, or the run would fail late, after the normal app is already built and notarised.
source "${0:A:h}/fdk_folder_check.zsh"
# What is missing, if anything.
fdk_missing=$(fdk_folder_missing "$MEEDYA_FDK_BUILD")
# Something missing: a real run stops, a dry run warns.
if [[ -n "$fdk_missing" ]]; then
    # The plain message: what is missing and how to point at the right folder.
    fdk_message="the private Plus FFmpeg folder $MEEDYA_FDK_BUILD is not complete: ${fdk_missing//$'\n'/; }. Build it with tools/build-plus-ffmpeg.zsh or set MEEDYA_FDK_BUILD to a complete folder (it needs ffmpeg-fdk, ffprobe-fdk and FDK Licenses, and ffmpeg-fdk must include libdvdcss)."
    # Dry run: warn.
    if [[ "$dry" == true ]]; then print -r -- "   WARNING: $fdk_message A real run would stop."
    # Real run: stop.
    else die "$fdk_message"; fi
# Complete: say so.
else
    # Say which folder is used.
    print -r -- "   The private Plus FFmpeg folder is complete: $MEEDYA_FDK_BUILD"
fi
# The Developer ID Application identity, found the way BuildApp.command finds it.
sign_identity=${MEEDYA_SIGN_IDENTITY:-$("$security" find-identity -v -p codesigning | /usr/bin/awk '/"Developer ID Application:/ { print $2; exit }')}
# Without one the build cannot be notarised.
if [[ -z "$sign_identity" ]]; then
    # Dry run: use a placeholder in the printed commands.
    if [[ "$dry" == true ]]; then sign_identity="<Developer ID Application identity>"; print -r -- "   WARNING: no Developer ID Application identity found; a real run would stop."
    # Real run: stop.
    else die "no Developer ID Application identity found by: security find-identity -v -p codesigning"; fi
# Found: say which (the identity is a certificate fingerprint, not a secret).
else
    # Say which identity is used.
    print -r -- "   Signing identity: $sign_identity"
fi
# The profile is tested with notarytool history, which only lists past submissions.
print -r -- "   Testing the notarisation profile: xcrun notarytool history --keychain-profile $profile"
# Dry run: show it.
if [[ "$dry" == true ]]; then
    # Print the profile check exactly as it would run.
    run "$xcrun" notarytool history --keychain-profile "$profile"
# Real run: run it, keeping what notarytool says out of sight (it is read only to tell a missing profile from another fault).
else
    # A private file for the error text.
    check_error=$(/usr/bin/mktemp "${TMPDIR:-/tmp}/MWBMPartners-TestBuild-check.XXXXXXXX")
    # A failed check.
    if ! "$xcrun" notarytool history --keychain-profile "$profile" >/dev/null 2>"$check_error"; then
        # Missing profile: give the owner the exact command to run themselves.
        if /usr/bin/grep -Eiq 'no keychain (password )?item (was )?(found )?for profile' "$check_error"; then
            # Remove the error file.
            /bin/rm -f -- "$check_error"
            # The message names the command; the owner types their own Apple ID and password.
            die "the notarisation profile \"$profile\" is missing. Please run this yourself (it asks you for the app-specific password; I never see or store it): xcrun notarytool store-credentials $profile --apple-id <your Apple ID> --team-id $team_id   Then run this script again."
        fi
        # Any other fault.
        /bin/rm -f -- "$check_error"
        # Stop with advice for the other kinds of fault.
        die "notarytool could not check the profile \"$profile\" for a reason other than a missing profile (no network, an agreement to accept, or a revoked password). Run: xcrun notarytool history --keychain-profile $profile  to see Apple's own message."
    fi
    # The profile works.
    /bin/rm -f -- "$check_error"
    # Say the profile works.
    print -r -- "   The profile works."
fi

# Scratch folder for the re-signed copy, the notarisation record and the mounted DMG; removed at the end.
if [[ "$dry" == true ]]; then
    # A placeholder shows in the printed commands.
    scratch="<scratch folder>"
# Real run: make a private folder.
else
    # Make the private scratch folder.
    scratch=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/MWBMPartners-TestBuild.XXXXXXXX")
fi
# The DMG's mount point and the normal-app copy taken from it.
mount_point="$scratch/dmg"
# A mounted flag so the clean-up knows whether to detach.
mounted=false
# Clean-up on any exit: detach the DMG if it is mounted, then remove the scratch folder (made by this script).
cleanup() {
    # Detach a still-mounted DMG.
    if [[ "$mounted" == true ]]; then "$hdiutil" detach "$mount_point" >/dev/null 2>&1 || true; fi
    # Remove the scratch folder; the placeholder is never a real path.
    if [[ "$dry" == false && -d "$scratch" ]]; then /bin/rm -rf -- "$scratch"; fi
}
# Run the clean-up whenever the script ends.
trap cleanup EXIT

# Step 1: the release build, which also makes the private Plus copy.
step "1. Release build (also makes the private Plus copy)"
# A marker file so the Plus copy can be shown to be newer than this build.
if [[ "$dry" == false ]]; then : > "$scratch/build-started"; fi
# Show the tool folders in use.
print -r -- "   MEEDYA_MEDIAINFO_BUILD=$MEEDYA_MEDIAINFO_BUILD"
# The IAMF decoder folder.
print -r -- "   MEEDYA_IAMFDEC_BUILD=$MEEDYA_IAMFDEC_BUILD"
# The FDK folder.
print -r -- "   MEEDYA_FDK_BUILD=$MEEDYA_FDK_BUILD"
# MKVToolNix: the folder or the build's own default.
print -r -- "   MEEDYA_MKVTOOLNIX_BUILD=${MEEDYA_MKVTOOLNIX_BUILD:-(not set: BuildApp.command uses the official MKVToolNix app)}"
# The analysis-summary helper: the file named, or a plain line saying this build has none.
if [[ -n "${MEEDYA_ANALYSIS_HELPER_BUILD:-}" ]]; then
    # Name the helper.
    print -r -- "   MEEDYA_ANALYSIS_HELPER_BUILD=$MEEDYA_ANALYSIS_HELPER_BUILD"
# Not set: say so, so the person knows.
else
    # No helper means no summary in the .meedyameta file.
    print -r -- "   No MEEDYA_ANALYSIS_HELPER_BUILD set: this build has no analysis-summary helper."
fi
# The build itself; env passes the words (quoted, so a path with spaces or & is safe).
run /usr/bin/env "${build_env[@]}" /bin/zsh "$repo/BuildApp.command" --release
# A real run must have produced the normal app and the Plus app.
if [[ "$dry" == false ]]; then
    # The normal app.
    [[ -d "$normal_app" ]] || die "the build did not make $normal_app"
    # The Plus app, newer than the build start (BuildApp only warns when the Plus copy fails, so an old one could linger).
    [[ -d "$plus_app" ]] || die "the build did not make the Plus copy $plus_app"
    # Newer than the marker.
    [[ "$plus_app/Contents/Info.plist" -nt "$scratch/build-started" ]] || die "the Plus copy is older than this build (BuildApp.command warned that it was not made)."
fi
# When a helper was given, both the normal app and the Plus app must contain it.
if [[ "$dry" == false && -n "${MEEDYA_ANALYSIS_HELPER_BUILD:-}" ]]; then
    # Check each app for the helper program.
    for helper_app in "$normal_app" "$plus_app"; do
        # Missing: stop with a plain message.
        [[ -f "$helper_app/Contents/MacOS/meedya-analysis-block" ]] || die "MEEDYA_ANALYSIS_HELPER_BUILD was given, but $helper_app has no Contents/MacOS/meedya-analysis-block."
    done
fi
# Version and build number of this build, read from the normal app.
if [[ "$dry" == true ]]; then
    # Unknown until the build has run.
    version="<version>"; build="<build>"
# Real run: read them.
else
    # Read the version from the normal app.
    version=$("$plistbuddy" -c 'Print CFBundleShortVersionString' "$normal_app/Contents/Info.plist")
    # The build number.
    build=$("$plistbuddy" -c 'Print CFBundleVersion' "$normal_app/Contents/Info.plist")
fi
# The architecture part of the DMG's name.
arch=$(/usr/bin/uname -m)
# The DMG the release build makes (A17.3); it exists only if the normal app was notarised.
dmg="$release_dir/MeedyaMuxer-$version-build$build-macOS-$arch.dmg"
# A real run needs the DMG: no DMG means the normal app was not notarised.
if [[ "$dry" == false && ! -f "$dmg" ]]; then die "no DMG at $dmg: the normal app was not notarised by the build. Read the build output."; fi

# Step 2: a scratch copy of the Plus app, re-signed with a secure timestamp (never in place).
step "2. Re-sign a scratch copy of the Plus app (hardened runtime, secure timestamp)"
# The scratch copy of the Plus app.
plus_copy="$scratch/plus/MeedyaMuxer.app"
# Make its folder and copy the app with ditto.
run /bin/mkdir -p "${plus_copy:h}"
# ditto keeps symbolic links, permissions and extended attributes.
run "$ditto" "$plus_app" "$plus_copy"
# The signing words, as BuildApp.command uses for a release build (kept here for the dry-run text).
sign=("$codesign" --force --options runtime --timestamp --sign "$sign_identity")
# Programs and libraries, then each add-on bundle with its own sandbox entitlements (D-443), then the app, all by one script that tests can run.
if [[ "$dry" == true ]]; then
    # The list depends on the built app, so describe it.
    print -r -- "   would find every Mach-O file inside the copy except those inside an add-on (.appex), sort deepest first and run for each:"
    # The command for one file.
    print -r -- "   would run: ${(j: :)${(q-)sign[@]}} <each Mach-O file>"
    # The add-on step.
    print -r -- "   would then sign each .appex bundle with --entitlements src/apple/MeedyaMuxerLiveActivity.entitlements, and the app with --entitlements src/apple/MeedyaMuxer.entitlements."
# Real run: the script does all three steps.
else
    "$repo/tools/resign_scratch_app.zsh" --app "$plus_copy" --identity "$sign_identity" --codesign "$codesign" --file "$file" \
        --app-entitlements "$repo/src/apple/MeedyaMuxer.entitlements" --addon-entitlements "$repo/src/apple/MeedyaMuxerLiveActivity.entitlements"
fi
# The re-signed copy must pass the strict check before it goes to Apple.
run "$codesign" --verify --deep --strict "$plus_copy"

# Step 3: notarise the copy (this submits to Apple; it publishes nothing).
step "3. Notarise the re-signed Plus copy"
# The notarisation record, kept in the scratch folder.
plus_record="$scratch/plus-notarisation.txt"
# notarize_release.zsh submits, waits, staples and checks with Gatekeeper.
run "$repo/tools/notarize_release.zsh" --bundle "$plus_copy" --record "$plus_record"
# The record must say Accepted (the script exits 0 for a missing profile too, so the record is read).
if [[ "$dry" == false ]]; then
    # Anything but Accepted stops the run.
    /usr/bin/grep -q '^Notarisation status: Accepted' "$plus_record" || die "the Plus copy was not notarised: $(/usr/bin/grep '^Notarisation status' "$plus_record" || print unknown)"
fi

# Step 4: check both apps.
step "4. Check both apps"
# check_app LABEL APP WANTS_FDK: the signature, ticket, Gatekeeper, version and build, and the FDK rule.
check_app() {
    # The label for messages, the app, and whether ffmpeg-fdk must be present (yes) or absent (no).
    local label=$1 app=$2 wants_fdk=$3 line
    # The strict signature check.
    run "$codesign" --verify --deep --strict "$app"
    # The stapled ticket.
    run "$xcrun" stapler validate "$app"
    # Gatekeeper must accept it as notarised, without asking Apple.
    run "$spctl" --assess --type execute -vv "$app"
    # Dry run: nothing more can be said about the real app.
    if [[ "$dry" == true ]]; then
        # Describe the remaining checks.
        print -r -- "   would check for $label: spctl says accepted and Notarized Developer ID; version and build number equal the build's; ffmpeg-fdk is $([[ $wants_fdk == yes ]] && print present || print absent)."
        # Nothing more to do in a dry run.
        return 0
    fi
    # Read Gatekeeper's answer (it prints on standard error).
    line=$("$spctl" --assess --type execute -vv "$app" 2>&1 || true)
    # It must say accepted and Notarized Developer ID.
    [[ "$line" == *accepted* && "$line" == *"source=Notarized Developer ID"* ]] || die "$label: Gatekeeper did not report accepted, Notarized Developer ID."
    # The version and build from the app's own Info.plist must be those of the build.
    [[ "$("$plistbuddy" -c 'Print CFBundleShortVersionString' "$app/Contents/Info.plist")" == "$version" && "$("$plistbuddy" -c 'Print CFBundleVersion' "$app/Contents/Info.plist")" == "$build" ]] || die "$label: version or build number differs from the build ($version build $build)."
    # Say what was read.
    print -r -- "   $label: version $version, build $build, build ID $("$plistbuddy" -c 'Print MacRemuxBuildID' "$app/Contents/Info.plist" 2>/dev/null || print unknown)."
    # The FDK rule (D-333): the normal app has none, the Plus copy has it.
    if [[ "$wants_fdk" == yes ]]; then
        # Plus: the encoder must be there.
        [[ -x "$app/Contents/MacOS/ffmpeg-fdk" ]] || die "$label: ffmpeg-fdk is missing from the Plus copy."
        # The private FFmpeg is a pair (D-436): ffprobe-fdk must be beside it.
        [[ -x "$app/Contents/MacOS/ffprobe-fdk" ]] || die "$label: ffprobe-fdk is missing from the Plus copy."
    # Normal: no file of that name anywhere in the app.
    else
        # No file of that name may exist anywhere in the normal app.
        [[ -z "$(/usr/bin/find "$app" \( -name 'ffmpeg-fdk' -o -name 'ffprobe-fdk' \) -print -quit)" ]] || die "$label: the normal app contains ffmpeg-fdk or ffprobe-fdk, which must never be in it."
    fi
    # The Live Activity add-on, when the app has one, must still be sandboxed (D-443): re-signing without its entitlements would strip that.
    if [[ -d "$app/Contents/PlugIns/MeedyaMuxerLiveActivity.appex" ]]; then
        # The entitlements the add-on carries now.
        [[ "$("$codesign" -d --entitlements :- "$app/Contents/PlugIns/MeedyaMuxerLiveActivity.appex" 2>/dev/null)" == *"com.apple.security.app-sandbox"* ]] || die "$label: the Live Activity add-on has lost its sandbox entitlement."
    fi
    # All passed for this app.
    print -r -- "   $label: all checks passed."
}
# The normal app is checked from the mounted, read-only DMG, as the run plan says.
run /bin/mkdir -p "$mount_point"
# Mount read-only, hidden from Finder, with no verification pass or opening.
run "$hdiutil" attach -readonly -nobrowse -noverify -noautoopen -mountpoint "$mount_point" "$dmg"
# From here a failure must still detach.
if [[ "$dry" == false ]]; then mounted=true; fi
# Check the app inside the DMG.
check_app "Normal app (from the DMG)" "$mount_point/MeedyaMuxer.app" no
# Keep a copy of the checked app, because the DMG is detached before the result folder is touched.
normal_copy="$scratch/normal/MeedyaMuxer.app"
# Make the folder for it.
run /bin/mkdir -p "${normal_copy:h}"
# Copy out of the read-only mount.
run "$ditto" "$mount_point/MeedyaMuxer.app" "$normal_copy"
# Detach the DMG.
run "$hdiutil" detach "$mount_point"
# It is no longer mounted.
mounted=false
# Check the Plus copy (the notarised, stapled scratch copy).
check_app "Plus copy" "$plus_copy" yes
# The two apps must come from the same build.
if [[ "$dry" == false ]]; then
    # The Plus copy was checked against the same version and build above, so nothing more is needed here.
    print -r -- "   Both apps are version $version, build $build."
fi

# Step 5: place the two apps in build/test/, replacing only the two apps and only after everything passed.
step "5. Place the apps in $test_dir"
# Make the result folder if it does not exist.
run /bin/mkdir -p "$test_dir"
# Stage both beside their final places, so a failed copy never damages the apps already there. A leftover staged folder from
# an earlier run that stopped is removed first (only these two exact paths), because ditto into an existing folder merges.
if [[ -n "$test_dir" ]]; then
    # Remove each leftover, if there.
    for leftover in "$test_dir/.MeedyaMuxer.app.new" "$test_dir/.MeedyaMuxerPlus.app.new"; do
        # Only when it is there.
        if [[ -e "$leftover" || "$dry" == true ]]; then run /bin/rm -rf -- "$leftover"; fi
    done
fi
run "$ditto" "$normal_copy" "$test_dir/.MeedyaMuxer.app.new"
# The Plus copy, under its own name.
run "$ditto" "$plus_copy" "$test_dir/.MeedyaMuxerPlus.app.new"
# The staged copies are checked once more.
for staged in "$test_dir/.MeedyaMuxer.app.new" "$test_dir/.MeedyaMuxerPlus.app.new"; do
    # Strict signature check.
    run "$codesign" --verify --deep --strict "$staged"
    # Ticket check.
    run "$xcrun" stapler validate "$staged"
done
# Keep the previous two apps (only these two names are touched; everything else in the folder stays). They are never deleted:
# they are moved into build/test/build<N>/, N being the previous app's build number (a number is added to the folder name
# when that folder already exists, so nothing is ever overwritten).
if [[ "$dry" == true ]]; then
    # Dry run: say what a real run would do.
    print -r -- "+ move any previous MeedyaMuxer.app and MeedyaMuxerPlus.app into $test_dir/build<previous build number>/"
elif [[ -e "$test_dir/MeedyaMuxer.app" || -e "$test_dir/MeedyaMuxerPlus.app" ]]; then
    # The previous build number, from the previous normal app (else the previous Plus app), else "unknown".
    previous_build=""
    for previous_app in "$test_dir/MeedyaMuxer.app" "$test_dir/MeedyaMuxerPlus.app"; do
        # The first readable build number wins.
        if [[ -z "$previous_build" && -f "$previous_app/Contents/Info.plist" ]]; then
            previous_build=$("$plistbuddy" -c 'Print CFBundleVersion' "$previous_app/Contents/Info.plist" 2>/dev/null) || previous_build=""
        fi
    done
    # Only plain digits and letters go into a folder name.
    previous_build=${previous_build//[^0-9A-Za-z]/}
    [[ -n "$previous_build" ]] || previous_build="unknown"
    # A folder that does not exist yet: build<N>, else build<N>-2, build<N>-3 and so on.
    archive="$test_dir/build$previous_build"
    suffix=2
    while [[ -e "$archive" ]]; do archive="$test_dir/build$previous_build-$suffix"; suffix=$((suffix + 1)); done
    run /bin/mkdir -- "$archive"
    for previous_app in MeedyaMuxer.app MeedyaMuxerPlus.app; do
        # Move each previous app that is there.
        if [[ -e "$test_dir/$previous_app" ]]; then run /bin/mv "$test_dir/$previous_app" "$archive/$previous_app"; fi
    done
fi
# Move the staged normal app into place.
run /bin/mv "$test_dir/.MeedyaMuxer.app.new" "$test_dir/MeedyaMuxer.app"
# Move the staged Plus app into place.
run /bin/mv "$test_dir/.MeedyaMuxerPlus.app.new" "$test_dir/MeedyaMuxerPlus.app"

# Final words: what was and was not done.
step "Done"
# Dry run summary.
if [[ "$dry" == true ]]; then
    # Say nothing was done.
    print -r -- "Dry run finished. Nothing was built, signed, notarised or copied."
# Real run summary.
else
    # Say what was placed where.
    print -r -- "Notarised test build $version build $build is in $test_dir (MeedyaMuxer.app and MeedyaMuxerPlus.app)."
    # The reminder that nothing left the machine except the Apple submission.
    print -r -- "Nothing was published, uploaded, tagged or merged. The Plus copy is private and must never be published (D-333)."
fi
