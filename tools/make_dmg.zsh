#!/bin/zsh
# Build, sign, notarise and staple a DMG from a notarised and stapled MeedyaMuxer app, then check the app inside it (D-135).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Usage: make_dmg.zsh APP.app OUTDIR [--record FILE.txt] [--release]
#
# Writes OUTDIR/MeedyaMuxer-<version>-build<N>-macOS-<arch>.dmg and its .sha256 file. The app must already be notarised
# and stapled (tools/notarize_release.zsh); an app that is not stapled is refused. Nothing is installed, nothing is
# written outside OUTDIR and a scratch folder, and /Applications is never touched (the Applications link inside the
# DMG only points at it). No administrator rights are needed. The DMG is mounted only read-only, in a scratch folder,
# to check the app inside it.
#
# Like the app, the DMG is signed with the Developer ID Application identity, submitted with `notarytool --wait`
# using the keychain profile MEEDYA_NOTARY_PROFILE (default MWBMPartners-Notary), stapled and checked by Gatekeeper.
# No password is read, printed or stored. Without the profile the DMG is built and marked NOT NOTARISED in the record;
# such a DMG is never published (D-135). Exit status: 0 when the DMG is notarised and verified, or when the profile is
# missing; 1 on any refusal or failed check.
#
# TEST SWITCH: MEEDYA_DMG_TEST_SKIP_NOTARISATION=1 skips signing, notarisation, stapling and the Gatekeeper checks, so
# tests can run the packaging steps on a generated stand-in app (tests/test_dmg.py). It is for tests ONLY: it is
# refused when --release is given, and BuildApp.command --release refuses it before building anything.

# Stop at the first failing command (-e) and treat an unset variable as an error (-u), so a typo can never silently produce a wrong DMG.
set -eu
# zsh option: a pipeline fails if ANY stage fails, not just the last one.
setopt pipefail

# The Apple Developer team ID (MWBM Partners LTD); not a secret, used only in the hint printed when the profile is missing (A16).
team_id=Y5XK559SV9
# Keychain profile that notarytool uses; MEEDYA_NOTARY_PROFILE overrides the machine-wide default. Only the name is held here, never a password.
profile=${MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary}
# One-line help text printed on any wrong command line.
usage="Usage: make_dmg.zsh APP.app OUTDIR [--record FILE.txt] [--release]"
# Values filled in by the argument loop below: the app to package, the output folder, the optional record file, and whether this is a release.
app=""
# Folder the finished DMG is written to.
outdir=""
# Optional text file that receives the notes of this run (never published).
record=""
# Becomes true with --release; release mode refuses test shortcuts.
release=false
# Walk the command-line arguments; (( $# )) is arithmetic and is true while any argument remains.
while (( $# )); do
    # Choose by the current argument: an option with a value, a flag, an unknown option, or a positional path.
    case "$1" in
        # --record takes the next word as the file; ${2:?} aborts with an error if it is missing; shift 2 drops both words.
        --record) record=${2:?}; shift 2 ;;
        # --release only sets a flag (it also forbids the test switch below); shift 1 drops it.
        --release) release=true; shift ;;
        # Any other word starting with '-' is an unknown option: show the usage on standard error and exit 2 (usage error).
        -*) print -u2 "$usage"; exit 2 ;;
        # A bare word: the first is the app, the second the output folder, a third is an error.
        *) if [[ -z "$app" ]]; then app=$1; elif [[ -z "$outdir" ]]; then outdir=$1; else print -u2 "$usage"; exit 2; fi; shift ;;
    esac
done
# Check the required arguments: both given, the app is a real folder (not a symbolic link) and its name ends in .app.
if [[ -z "$app" || -z "$outdir" || ! -d "$app" || -L "$app" || "$app" != *.app ]]; then
    # print -u2 writes the usage text to standard error.
    print -u2 "$usage"
    # Exit status 2 means wrong usage.
    exit 2
fi
# skip becomes true only in test mode, where signing, notarisation and Gatekeeper checks are left out.
skip=false
# The test switch (tests/test_dmg.py) is honoured only when set and not empty; ${VAR:-} avoids the -u error when unset.
if [[ -n "${MEEDYA_DMG_TEST_SKIP_NOTARISATION:-}" ]]; then
    # A release must never come from test mode, so refuse the combination.
    if [[ "$release" == true ]]; then
        # Explain the refusal on standard error.
        print -u2 "MEEDYA_DMG_TEST_SKIP_NOTARISATION is for tests only and is refused for a release. Unset it."
        # Exit status 1 means the run failed.
        exit 1
    fi
    # Test mode accepted: turn the skips on.
    skip=true
    # Say loudly, on standard error, that this DMG is not notarised.
    print -u2 "TEST MODE: signing, notarisation and Gatekeeper checks are skipped. This DMG is NOT NOTARISED."
fi
# zsh modifier :a makes the path absolute and removes . and .. parts, so later cd and checks cannot be fooled by relative paths.
app=${app:a}
# The private plus copy holds encoders that may not be distributed, so it is never packaged (D-333).
if [[ -e "$app/Contents/MacOS/ffmpeg-fdk" || -e "$app/Contents/MacOS/ffprobe-fdk" || -e "$app/Contents/Resources/FDK Licenses" ]]; then
    print -u2 "This app contains the FDK AAC encoder and may not be distributed. No DMG is made."
    exit 1
fi
# libdvdcss (the DVD decryption library, D-508) is built INTO the private ffmpeg-fdk, so the app is refused when a file is named after it, or when any program or library in the app holds its code (the function name dvdcss_open).
if [[ -n "$(/usr/bin/find "$app" -iname '*libdvdcss*' -print -quit 2>/dev/null)" ]] \
   || /usr/bin/grep -rqa -e 'dvdcss_open' "$app/Contents/MacOS" "$app/Contents/Frameworks" 2>/dev/null; then
    print -u2 "This app contains libdvdcss (DVD decryption) and may not be distributed. No DMG is made."
    exit 1
fi
# Same for the output folder.
outdir=${outdir:a}
# Safety rule: this script never writes into /Applications (the DMG only links to it).
if [[ "$outdir" == /Applications || "$outdir" == /Applications/* ]]; then
    # Explain the refusal.
    print -u2 "Refusing to write into /Applications."
    # Fail without writing anything.
    exit 1
fi
# Create the output folder (and parents) if needed; -p makes it harmless when it exists.
mkdir -p "$outdir"

# The app's Info.plist, which holds its version and build number.
plist="$app/Contents/Info.plist"
# Marketing version (CFBundleShortVersionString) via PlistBuddy; '|| true' keeps -e from aborting, the empty result is tested below.
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$plist" 2>/dev/null || true)
# Build number (CFBundleVersion); per A18 this is the one counter that only goes up and appears in the DMG name.
build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$plist" 2>/dev/null || true)
# MacRemuxBuildID, the app's own build identifier; compared again with the copy inside the DMG at step 5.
build_id=$(/usr/libexec/PlistBuddy -c 'Print MacRemuxBuildID' "$plist" 2>/dev/null || true)
# Without both numbers the file name cannot be built, so stop.
if [[ -z "$version" || -z "$build" ]]; then
    # Explain what is missing.
    print -u2 "The app has no version and build number in Info.plist."
    # Fail: no file name can be built.
    exit 1
fi
# The architecture comes from the app's own program, and falls back to this Mac's.
executable=$(/usr/libexec/PlistBuddy -c 'Print CFBundleExecutable' "$plist" 2>/dev/null || true)
# The CPU architecture for the DMG name; empty until worked out below.
arch=""
# lipo -archs lists the architectures inside the app's program (for example arm64).
if [[ -n "$executable" && -f "$app/Contents/MacOS/$executable" ]]; then
    # The architectures as text (for example arm64); `|| true` keeps set -e from stopping the script when lipo fails.
    arch=$(/usr/bin/lipo -archs "$app/Contents/MacOS/$executable" 2>/dev/null || true)
fi
# If lipo said nothing, or listed several (a universal binary has a space between names), use this Mac's architecture from uname -m.
if [[ -z "$arch" || "$arch" == *" "* ]]; then arch=$(/usr/bin/uname -m); fi
# File name per A17: <App>-<version>-build<N>-macOS-<arch>.dmg.
dmg_name="MeedyaMuxer-$version-build$build-macOS-$arch.dmg"
# Full path of the DMG to write.
dmg="$outdir/$dmg_name"
# Default notarisation record file in the output folder, used when --record was not given (the record stays on this machine, A17).
[[ -n "$record" ]] || record="$outdir/MeedyaMuxer-macOS-$arch-notarisation.txt"
# Never overwrite an earlier DMG: refuse and ask for a new output folder.
if [[ -e "$dmg" ]]; then
    # Name the existing file.
    print -u2 "$dmg already exists. Choose a new output folder."
    # Fail without touching the earlier DMG.
    exit 1
fi

# The app must be stapled: a DMG of an app that is not would put an un-notarised app in front of people.
# Outside test mode the app must already be stapled (checked with stapler validate).
if [[ "$skip" == false ]]; then
    # stapler validate exits non-zero when no notarisation ticket is attached; the output is not needed.
    if ! /usr/bin/xcrun stapler validate "$app" >/dev/null 2>&1; then
        # Tell the person how to fix it.
        print -u2 "The app is not stapled (xcrun stapler validate failed). Notarise and staple it first: tools/notarize_release.zsh."
        # Fail: only a stapled app may be packaged.
        exit 1
    fi
fi

# Private scratch folder (mktemp -d makes a new, unique, owner-only folder under TMPDIR).
work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/MeedyaMuxer-dmg.XXXXXXXX")
# Where the finished DMG is mounted read-only for the final checks.
mountpoint="$work/mount"
# Remembers whether the DMG is attached, so the cleanup knows to detach it.
mounted=false
# Runs at exit (trap below), on success or failure: detach the DMG if still mounted (forcing it if the plain detach fails), then delete the scratch folder.
cleanup() {
    # Detach quietly; try -force as a second attempt; never let a detach failure change the exit status.
    if [[ "$mounted" == true ]]; then /usr/bin/hdiutil detach "$mountpoint" >/dev/null 2>&1 || /usr/bin/hdiutil detach -force "$mountpoint" >/dev/null 2>&1 || true; fi
    # Delete the scratch folder; '--' stops a name beginning with '-' being read as an option.
    /bin/rm -rf -- "$work"
}
# Make cleanup run whenever the script ends for any reason.
trap cleanup EXIT

# Append one line to the notarisation record file (print -r prints it unchanged, without escape processing).
note() { print -r -- "$*" >> "$record"; }

# 1. The disk image: the stapled app, a link to Applications, and the window's picture and icon places (D-135, D-145).
# They are written by the vendored dmgbuild (third_party/dmgbuild), without the Finder or administrator rights. Only the
# exact vendored files, as SHA256SUMS lists them, are run.
# The repository root: ${0:A:h:h} is this script's absolute path with the file name, then the tools folder, removed.
repo=${0:A:h:h}
# The vendored dmgbuild library that builds the DMG window layout without Finder scripting.
vendor="$repo/third_party/dmgbuild"
# Every file in the folder, at any depth, must be pinned, and nothing else may be there (a stray module would be imported).
# Check the vendored files against SHA256SUMS before running any of them. -I isolates Python from the environment, -S skips site packages, -B writes no .pyc files.
if ! /usr/bin/python3 -I -S -B "$repo/tools/check_vendored.py" "$vendor"; then
    # No DMG was made: the build tool files were changed or damaged.
    print -u2 "The files in third_party/dmgbuild do not match SHA256SUMS. No DMG was made."
    # Fail before running anything from third_party.
    exit 1
fi
# Folder for the generated window background picture.
art="$work/art"
# Create the picture folder, the mount point and a private TMPDIR for the build.
mkdir -p "$art" "$mountpoint" "$work/tmp"
# Progress line for the person running the script.
print -r -- "Building $dmg_name ..."
# Run the Swift script that draws the window background into $art (a separate module cache keeps it inside the scratch folder).
/usr/bin/xcrun swift -module-cache-path "$work/modules" "$repo/tools/dmg_background.swift" "$art"
# No silent fallback to a plain DMG: if this fails, no DMG is made. PATH holds only macOS's own tools.
# Build the image with dmgbuild. env gives the child a minimal PATH of macOS's own tools and a private TMPDIR; -s names the settings file, -D defines values it reads; the last two words are the volume name and the output file.
/usr/bin/env PATH=/usr/bin:/bin:/usr/sbin:/sbin TMPDIR="$work/tmp" /usr/bin/python3 -I -S -B "$repo/tools/run_dmgbuild.py" \
    -s "$repo/tools/dmg_settings.py" -D "app=$app" -D "background=$art/background.png" "MeedyaMuxer $version" "$work/image.dmg"
# Move the finished image to its final name in the output folder.
/bin/mv -- "$work/image.dmg" "$dmg"

# The status line for the record; stays NOT NOTARISED unless every step below succeeds.
dmg_status="NOT NOTARISED"
# Apple's ID for the submission, filled in at step 4.
submission_id=""
# The Gatekeeper verdict line for the DMG, for the record.
spctl_line=""
# Test mode skips every Apple step and is labelled so in the status.
if [[ "$skip" == true ]]; then
    # The label that will appear in the record for test runs.
    dmg_status="NOT NOTARISED (test switch; packaging steps only)"
else
    # 2. Sign the DMG with the same Developer ID Application identity as the app.
    # The signing identity: MEEDYA_SIGN_IDENTITY if set, else the first Developer ID Application certificate that security find-identity lists (awk takes the second field, the hash).
    identity=${MEEDYA_SIGN_IDENTITY:-$(/usr/bin/security find-identity -v -p codesigning \
        | /usr/bin/awk '/"Developer ID Application:/ { print $2; exit }')}
    # No identity means no signature and so no notarisation: record that and stop.
    if [[ -z "$identity" || "$identity" == - ]]; then
        # Say why notarisation cannot go on.
        print -u2 "No Developer ID Application identity found; a DMG cannot be notarised without one."
        # Record it so the build notes say NOT NOTARISED.
        note "DMG $dmg_name: NOT NOTARISED (no Developer ID Application identity)"
        # Fail.
        exit 1
    fi
    # Sign the DMG; --timestamp adds Apple's secure timestamp, which notarisation requires.
    /usr/bin/codesign --force --sign "$identity" --timestamp "$dmg"
    # Check the signature just made.
    /usr/bin/codesign --verify --strict "$dmg"

    # 3. Is the profile there? Same rules as notarize_release.zsh (D-098): only a missing profile skips notarisation.
    # File that catches notarytool's error text, so a missing profile can be told from other failures.
    check_error="$work/check-error.txt"
    # Cheap test of the profile (the only test A16 allows); no credential is read or shown.
    if ! /usr/bin/xcrun notarytool history --keychain-profile "$profile" >/dev/null 2>"$check_error"; then
        # Only the 'no keychain item for profile' message counts as a missing profile (D-098); the DMG is kept but marked and the script exits 0.
        if /usr/bin/grep -Eiq 'no keychain (password )?item (was )?(found )?for profile' "$check_error"; then
            # Tell the person which profile is missing.
            print -r -- "Notarisation profile \"$profile\": profile not found."
            # The one-time command that stores the credentials (the person runs it, never this script).
            print -r -- "NOT NOTARISED: the DMG is built but must not be published. Run once: xcrun notarytool store-credentials $profile --apple-id YOUR_APPLE_ID --team-id $team_id"
            # Record that this DMG must not be published.
            note "DMG $dmg_name: NOT NOTARISED (profile \"$profile\" not found); never publish this file"
            # Exit 0: the DMG is kept but marked, so the build is not reported as broken.
            exit 0
        fi
        # Any other notarytool failure is a real error, not a skip: record it and exit 1.
        print -u2 -r -- "Notarisation could not check profile \"$profile\": notarytool failed for a reason other than a missing profile."
        # Record that the check itself failed.
        note "DMG $dmg_name: NOT CHECKED (notarytool failed for profile \"$profile\"); never publish this file"
        # Fail: the DMG is not published.
        exit 1
    fi

    # 4. Submit the DMG itself, wait for Apple, staple the ticket into it.
    print -r -- "Submitting the DMG to Apple for notarisation (this can take several minutes)..."
    # File that receives notarytool's JSON answer.
    result="$work/submit.json"
    # Upload the DMG and wait (--wait) up to 30 minutes (1800 seconds) for Apple's verdict; '|| true' lets the script read the answer and decide itself.
    /usr/bin/xcrun notarytool submit "$dmg" --keychain-profile "$profile" --wait --timeout 1800 --output-format json > "$result" || true
    # Read the submission id from the JSON; the one-line Python program runs isolated (-I) and prints '' if the key is absent.
    submission_id=$(/usr/bin/python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' "$result" 2>/dev/null || true)
    # Read the status word ('Accepted', 'Invalid', ...) the same way.
    outcome=$(/usr/bin/python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' "$result" 2>/dev/null || true)
    # Show the submission ID and Apple's status.
    print -r -- "DMG submission ID: ${submission_id:-unknown}   Status: ${outcome:-unknown}"
    # Anything but Accepted is a refusal: show Apple's log if there is an id, record it, exit 1.
    if [[ "$outcome" != Accepted ]]; then
        # Say Apple refused it.
        print -u2 -r -- "Apple did not accept the DMG (status: ${outcome:-unknown})."
        # Print Apple's log to standard error when there is a submission ID (`|| true` ignores a failure to fetch it).
        [[ -z "$submission_id" ]] || /usr/bin/xcrun notarytool log "$submission_id" --keychain-profile "$profile" >&2 2>&1 || true
        # Record the refusal.
        note "DMG $dmg_name: NOT NOTARISED (Apple status ${outcome:-unknown}); submission ID ${submission_id:-unknown}; never publish this file"
        # Fail.
        exit 1
    fi
    # Attach the notarisation ticket to the DMG so it checks out offline.
    /usr/bin/xcrun stapler staple "$dmg"
    # Confirm the ticket is attached.
    /usr/bin/xcrun stapler validate "$dmg"
    # Ask Gatekeeper (spctl) to assess the DMG as an opened disk image; 2>&1 keeps its message, which goes to standard error.
    assessment=$(/usr/sbin/spctl --assess --type open --context context:primary-signature -vv "$dmg" 2>&1 || true)
    # Show the assessment in the output.
    print -r -- "$assessment"
    # Both words must appear: 'accepted' and 'source=Notarized Developer ID' (A17.1); otherwise the DMG is not publishable.
    if [[ "$assessment" != *accepted* || "$assessment" != *"source=Notarized Developer ID"* ]]; then
        # Say what was missing.
        print -u2 -r -- "Gatekeeper did not report \"accepted source=Notarized Developer ID\" for the DMG."
        # Record that the DMG was not verified.
        note "DMG $dmg_name: NOT VERIFIED (stapled, but Gatekeeper did not accept it as notarised); submission ID $submission_id; never publish this file"
        # Fail.
        exit 1
    fi
    # zsh expansion: split the text into lines (f flag) and take the first line matching *source=* (subscript (r)), for the record.
    spctl_line=${${(f)assessment}[(r)*source=*]}
    # The status word recorded for the DMG.
    dmg_status="Accepted, stapled and checked by Gatekeeper"
fi

# 5. Check the app INSIDE the DMG, from a read-only mount in a scratch folder.
# Mount the DMG read-only (-readonly), hidden from Finder (-nobrowse), without opening a window (-noautoopen), at the scratch mount point.
/usr/bin/hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$mountpoint" "$dmg" >/dev/null
# From now on the cleanup trap must detach it.
mounted=true
# The app as it sits inside the mounted DMG.
inside="$mountpoint/MeedyaMuxer.app"
# Report a failed check on standard error, record it as NOT VERIFIED and exit 1. $1 is the reason.
fail() { print -u2 -r -- "Check of the app inside the DMG failed: $1"; note "DMG $dmg_name: NOT VERIFIED ($1); never publish this file"; exit 1; }
# The app must be in the image.
[[ -d "$inside" ]] || fail "MeedyaMuxer.app is missing"
# The Applications entry must be a symbolic link that points exactly at /Applications.
[[ -L "$mountpoint/Applications" && "$(/usr/bin/readlink "$mountpoint/Applications")" == /Applications ]] || fail "the Applications link is missing"
# Version, build number and build ID read from the copy inside the DMG.
inside_version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$inside/Contents/Info.plist")
# The build number inside the DMG.
inside_build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$inside/Contents/Info.plist")
# The build ID inside the DMG (empty if absent).
inside_id=$(/usr/libexec/PlistBuddy -c 'Print MacRemuxBuildID' "$inside/Contents/Info.plist" 2>/dev/null || true)
# All three must equal the app that was packaged.
[[ "$inside_version" == "$version" && "$inside_build" == "$build" && "$inside_id" == "$build_id" ]] \
    || fail "version or build ID differs from the app (inside: $inside_version build $inside_build $inside_id)"
# The window the person sees: the picture, the two icon places and nothing else showing (D-145).
# The Finder window settings (.DS_Store) and the background picture must exist.
[[ -f "$mountpoint/.DS_Store" && -f "$mountpoint/.background.tiff" ]] || fail "the window settings or background picture are missing"
# Second check of the Applications link target.
[[ "$(/usr/bin/readlink "$mountpoint/Applications")" == /Applications ]] || fail "the Applications link is wrong"
# List what a person would see in the window; hidden dot-files are not listed by ls without -a.
extra=$(/bin/ls "$mountpoint" | /usr/bin/grep -vx -e MeedyaMuxer.app -e Applications || true)
# Nothing may show except the app and the Applications link.
[[ -z "$extra" ]] || fail "unexpected items show in the window: $extra"
# Read the .DS_Store with the vendored ds_store module and assert the two icon places and that the background type is 2 (a picture). A failed assert makes Python exit non-zero, which triggers fail.
/usr/bin/python3 -I -B -c 'import sys; sys.path.insert(0, sys.argv[2])
from ds_store import DSStore
with DSStore.open(sys.argv[1], "r") as found:
    assert tuple(found["MeedyaMuxer.app"]["Iloc"]) == (170, 150)
    assert tuple(found["Applications"]["Iloc"]) == (490, 150)
    assert found["."]["icvp"]["backgroundType"] == 2' "$mountpoint/.DS_Store" "$vendor" \
    || fail "the icon places or background are not as planned"
# If the source app has the optional ImagePrepare helper, the copy in the DMG must have it and it must be executable.
if [[ -e "$app/Contents/MacOS/ImagePrepare" ]]; then
    # `fail` stops the run with the given message when the helper is missing or not executable.
    [[ -x "$inside/Contents/MacOS/ImagePrepare" ]] || fail "ImagePrepare is missing"
fi
# The helper programs built into the app (#712): whichever the source app has, the copy in the DMG must have, executable.
for shipped_helper in hdr_measure pgs_states pgs_ocr pgs_images; do
    # Only the ones the source app has are asked for (pgs_images is optional).
    if [[ -e "$app/Contents/MacOS/$shipped_helper" ]]; then
        [[ -x "$inside/Contents/MacOS/$shipped_helper" ]] || fail "$shipped_helper is missing"
    fi
done
# The Live Activity add-on (D-440, D-441) is optional. When the packaged app has it, the copy in the DMG must have it too, with the
# same version and build number as the app (A18); when the app has none, nothing is asked.
live_appex="Contents/PlugIns/MeedyaMuxerLiveActivity.appex"
if [[ -e "$app/$live_appex" ]]; then
    # The add-on must be in the image.
    [[ -d "$inside/$live_appex" ]] || fail "the Live Activity add-on is missing"
    # Its version and build number, read from its own Info.plist inside the DMG.
    live_version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$inside/$live_appex/Contents/Info.plist" 2>/dev/null || true)
    # The add-on's build number.
    live_build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$inside/$live_appex/Contents/Info.plist" 2>/dev/null || true)
    # Both must equal the app's.
    [[ "$live_version" == "$version" && "$live_build" == "$build" ]] \
        || fail "the Live Activity add-on's version differs from the app (add-on: $live_version build $live_build)"
    # Its bundle id must be the add-on's own (D-443), or the system would not treat it as the Live Activity add-on.
    live_id=$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$inside/$live_appex/Contents/Info.plist" 2>/dev/null || true)
    # Anything else is refused.
    [[ "$live_id" == com.MeedyaSuite.MeedyaMuxer.LiveActivity ]] || fail "the Live Activity add-on has the wrong bundle id (${live_id:-none})"
    # It must still be sandboxed (D-443): a re-signing without its entitlements file strips the sandbox, and macOS would very likely refuse to load it.
    live_entitlements=$(/usr/bin/codesign -d --entitlements :- "$inside/$live_appex" 2>/dev/null || true)
    # The entitlements must name the app sandbox and set it to true.
    [[ "$live_entitlements" == *com.apple.security.app-sandbox*"<true/>"* ]] || fail "the Live Activity add-on is not sandboxed (its sandbox entitlement is missing)"
fi
# Gatekeeper verdict line for the app inside, for the record.
inside_spctl=""
# Apple-side checks of the inner app; skipped in test mode.
if [[ "$skip" == false ]]; then
    # Verify the signature of the app and everything nested in it, strictly.
    /usr/bin/codesign --verify --deep --strict "$inside" || fail "codesign --verify --deep --strict failed"
    # The app inside must still carry its ticket.
    /usr/bin/xcrun stapler validate "$inside" >/dev/null || fail "the app inside is not stapled"
    # The Live Activity add-on, when present, must be signed validly (it was signed before the app, so the app's seal covers it).
    if [[ -e "$app/$live_appex" ]]; then
        /usr/bin/codesign --verify --strict "$inside/$live_appex" || fail "the Live Activity add-on is not signed validly"
    fi
    # Gatekeeper's assessment of the app as an executable.
    inside_assessment=$(/usr/sbin/spctl --assess --type execute -vv "$inside" 2>&1 || true)
    # Show the app's assessment.
    print -r -- "$inside_assessment"
    # Same two-phrase test as for the DMG.
    [[ "$inside_assessment" == *accepted* && "$inside_assessment" == *"source=Notarized Developer ID"* ]] \
        || fail "Gatekeeper did not report Notarized Developer ID for the app inside"
    # The first line naming the source, for the record.
    inside_spctl=${${(f)inside_assessment}[(r)*source=*]}
fi
# Unmount before computing the checksum (the file must not be in use).
/usr/bin/hdiutil detach "$mountpoint" >/dev/null
# Tell the cleanup trap there is nothing left to detach.
mounted=false

# 6. Checksum and record.
# Write the .sha256 file; cd inside a subshell so the file records the bare name, not a full path (A17.2: DMG plus checksum are what is published).
(cd "$outdir" && /usr/bin/shasum -a 256 "$dmg_name" > "$dmg_name.sha256")
# Take just the hash (first field) of the checksum file for the record and the output.
sha=$(/usr/bin/awk '{ print $1 }' "$dmg.sha256")
# Blank line, then the record of this DMG. Only the status goes into release notes (A17.2); the record stays on this machine.
note ""
# Name of the DMG file.
note "DMG: $dmg_name"
# The notarisation status of the DMG.
note "DMG notarisation status: $dmg_status"
# The submission ID, only when there is one.
[[ -z "$submission_id" ]] || note "DMG submission ID: $submission_id"
# The DMG's spctl line, only when there is one.
[[ -z "$spctl_line" ]] || note "DMG spctl: $spctl_line"
# The app's spctl line, only when there is one.
[[ -z "$inside_spctl" ]] || note "App inside the DMG, spctl: $inside_spctl"
# The SHA-256 checksum of the DMG.
note "DMG SHA-256: $sha"
# Last three lines of output are for the caller: the DMG path, its hash and its status.
print -r -- "$dmg"
# Second output line: the checksum.
print -r -- "SHA-256: $sha"
# Third output line: the status.
print -r -- "DMG status: $dmg_status"
