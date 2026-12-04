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

set -eu
setopt pipefail

team_id=Y5XK559SV9
profile=${MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary}
usage="Usage: make_dmg.zsh APP.app OUTDIR [--record FILE.txt] [--release]"
app=""
outdir=""
record=""
release=false
while (( $# )); do
    case "$1" in
        --record) record=${2:?}; shift 2 ;;
        --release) release=true; shift ;;
        -*) print -u2 "$usage"; exit 2 ;;
        *) if [[ -z "$app" ]]; then app=$1; elif [[ -z "$outdir" ]]; then outdir=$1; else print -u2 "$usage"; exit 2; fi; shift ;;
    esac
done
if [[ -z "$app" || -z "$outdir" || ! -d "$app" || -L "$app" || "$app" != *.app ]]; then
    print -u2 "$usage"
    exit 2
fi
skip=false
if [[ -n "${MEEDYA_DMG_TEST_SKIP_NOTARISATION:-}" ]]; then
    if [[ "$release" == true ]]; then
        print -u2 "MEEDYA_DMG_TEST_SKIP_NOTARISATION is for tests only and is refused for a release. Unset it."
        exit 1
    fi
    skip=true
    print -u2 "TEST MODE: signing, notarisation and Gatekeeper checks are skipped. This DMG is NOT NOTARISED."
fi
app=${app:a}
outdir=${outdir:a}
if [[ "$outdir" == /Applications || "$outdir" == /Applications/* ]]; then
    print -u2 "Refusing to write into /Applications."
    exit 1
fi
mkdir -p "$outdir"

plist="$app/Contents/Info.plist"
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$plist" 2>/dev/null || true)
build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$plist" 2>/dev/null || true)
build_id=$(/usr/libexec/PlistBuddy -c 'Print MacRemuxBuildID' "$plist" 2>/dev/null || true)
if [[ -z "$version" || -z "$build" ]]; then
    print -u2 "The app has no version and build number in Info.plist."
    exit 1
fi
# The architecture comes from the app's own program, and falls back to this Mac's.
executable=$(/usr/libexec/PlistBuddy -c 'Print CFBundleExecutable' "$plist" 2>/dev/null || true)
arch=""
if [[ -n "$executable" && -f "$app/Contents/MacOS/$executable" ]]; then
    arch=$(/usr/bin/lipo -archs "$app/Contents/MacOS/$executable" 2>/dev/null || true)
fi
if [[ -z "$arch" || "$arch" == *" "* ]]; then arch=$(/usr/bin/uname -m); fi
dmg_name="MeedyaMuxer-$version-build$build-macOS-$arch.dmg"
dmg="$outdir/$dmg_name"
[[ -n "$record" ]] || record="$outdir/MeedyaMuxer-macOS-$arch-notarisation.txt"
if [[ -e "$dmg" ]]; then
    print -u2 "$dmg already exists. Choose a new output folder."
    exit 1
fi

# The app must be stapled: a DMG of an app that is not would put an un-notarised app in front of people.
if [[ "$skip" == false ]]; then
    if ! /usr/bin/xcrun stapler validate "$app" >/dev/null 2>&1; then
        print -u2 "The app is not stapled (xcrun stapler validate failed). Notarise and staple it first: tools/notarize_release.zsh."
        exit 1
    fi
fi

work=$(/usr/bin/mktemp -d "${TMPDIR:-/tmp}/MeedyaMuxer-dmg.XXXXXXXX")
mountpoint="$work/mount"
mounted=false
cleanup() {
    if [[ "$mounted" == true ]]; then /usr/bin/hdiutil detach "$mountpoint" >/dev/null 2>&1 || /usr/bin/hdiutil detach -force "$mountpoint" >/dev/null 2>&1 || true; fi
    /bin/rm -rf -- "$work"
}
trap cleanup EXIT

note() { print -r -- "$*" >> "$record"; }

# 1. The disk image: the stapled app, a link to Applications, and the window's picture and icon places (D-135, D-145).
# They are written by the vendored dmgbuild (third_party/dmgbuild), without the Finder or administrator rights. Only the
# exact vendored files, as SHA256SUMS lists them, are run.
repo=${0:A:h:h}
vendor="$repo/third_party/dmgbuild"
listed=$(/usr/bin/awk '$2 !~ /^licences\// { print $2 }' "$vendor/SHA256SUMS" | /usr/bin/sort)
present=$(cd "$vendor" && /usr/bin/find dmgbuild ds_store mac_alias ! -type d | /usr/bin/sort)
if [[ -z "$listed" || "$listed" != "$present" ]] || ! (cd "$vendor" && /usr/bin/shasum -a 256 -c SHA256SUMS >/dev/null 2>&1); then
    print -u2 "The files in third_party/dmgbuild do not match SHA256SUMS. No DMG was made."
    exit 1
fi
art="$work/art"
mkdir -p "$art" "$mountpoint" "$work/tmp"
print -r -- "Building $dmg_name ..."
/usr/bin/xcrun swift -module-cache-path "$work/modules" "$repo/tools/dmg_background.swift" "$art"
# No silent fallback to a plain DMG: if this fails, no DMG is made. PATH holds only macOS's own tools.
/usr/bin/env PATH=/usr/bin:/bin:/usr/sbin:/sbin TMPDIR="$work/tmp" /usr/bin/python3 -I -B "$repo/tools/run_dmgbuild.py" \
    -s "$repo/tools/dmg_settings.py" -D "app=$app" -D "background=$art/background.png" "MeedyaMuxer $version" "$work/image.dmg"
/bin/mv -- "$work/image.dmg" "$dmg"

dmg_status="NOT NOTARISED"
submission_id=""
spctl_line=""
if [[ "$skip" == true ]]; then
    dmg_status="NOT NOTARISED (test switch; packaging steps only)"
else
    # 2. Sign the DMG with the same Developer ID Application identity as the app.
    identity=${MEEDYA_SIGN_IDENTITY:-$(/usr/bin/security find-identity -v -p codesigning \
        | /usr/bin/awk '/"Developer ID Application:/ { print $2; exit }')}
    if [[ -z "$identity" || "$identity" == - ]]; then
        print -u2 "No Developer ID Application identity found; a DMG cannot be notarised without one."
        note "DMG $dmg_name: NOT NOTARISED (no Developer ID Application identity)"
        exit 1
    fi
    /usr/bin/codesign --force --sign "$identity" --timestamp "$dmg"
    /usr/bin/codesign --verify --strict "$dmg"

    # 3. Is the profile there? Same rules as notarize_release.zsh (D-098): only a missing profile skips notarisation.
    check_error="$work/check-error.txt"
    if ! /usr/bin/xcrun notarytool history --keychain-profile "$profile" >/dev/null 2>"$check_error"; then
        if /usr/bin/grep -Eiq 'no keychain (password )?item (was )?(found )?for profile' "$check_error"; then
            print -r -- "Notarisation profile \"$profile\": profile not found."
            print -r -- "NOT NOTARISED: the DMG is built but must not be published. Run once: xcrun notarytool store-credentials $profile --apple-id YOUR_APPLE_ID --team-id $team_id"
            note "DMG $dmg_name: NOT NOTARISED (profile \"$profile\" not found); never publish this file"
            exit 0
        fi
        print -u2 -r -- "Notarisation could not check profile \"$profile\": notarytool failed for a reason other than a missing profile."
        note "DMG $dmg_name: NOT CHECKED (notarytool failed for profile \"$profile\"); never publish this file"
        exit 1
    fi

    # 4. Submit the DMG itself, wait for Apple, staple the ticket into it.
    print -r -- "Submitting the DMG to Apple for notarisation (this can take several minutes)..."
    result="$work/submit.json"
    /usr/bin/xcrun notarytool submit "$dmg" --keychain-profile "$profile" --wait --timeout 1800 --output-format json > "$result" || true
    submission_id=$(/usr/bin/python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("id",""))' "$result" 2>/dev/null || true)
    outcome=$(/usr/bin/python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status",""))' "$result" 2>/dev/null || true)
    print -r -- "DMG submission ID: ${submission_id:-unknown}   Status: ${outcome:-unknown}"
    if [[ "$outcome" != Accepted ]]; then
        print -u2 -r -- "Apple did not accept the DMG (status: ${outcome:-unknown})."
        [[ -z "$submission_id" ]] || /usr/bin/xcrun notarytool log "$submission_id" --keychain-profile "$profile" >&2 2>&1 || true
        note "DMG $dmg_name: NOT NOTARISED (Apple status ${outcome:-unknown}); submission ID ${submission_id:-unknown}; never publish this file"
        exit 1
    fi
    /usr/bin/xcrun stapler staple "$dmg"
    /usr/bin/xcrun stapler validate "$dmg"
    assessment=$(/usr/sbin/spctl --assess --type open --context context:primary-signature -vv "$dmg" 2>&1 || true)
    print -r -- "$assessment"
    if [[ "$assessment" != *accepted* || "$assessment" != *"source=Notarized Developer ID"* ]]; then
        print -u2 -r -- "Gatekeeper did not report \"accepted source=Notarized Developer ID\" for the DMG."
        note "DMG $dmg_name: NOT VERIFIED (stapled, but Gatekeeper did not accept it as notarised); submission ID $submission_id; never publish this file"
        exit 1
    fi
    spctl_line=${${(f)assessment}[(r)*source=*]}
    dmg_status="Accepted, stapled and checked by Gatekeeper"
fi

# 5. Check the app INSIDE the DMG, from a read-only mount in a scratch folder.
/usr/bin/hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$mountpoint" "$dmg" >/dev/null
mounted=true
inside="$mountpoint/MeedyaMuxer.app"
fail() { print -u2 -r -- "Check of the app inside the DMG failed: $1"; note "DMG $dmg_name: NOT VERIFIED ($1); never publish this file"; exit 1; }
[[ -d "$inside" ]] || fail "MeedyaMuxer.app is missing"
[[ -L "$mountpoint/Applications" && "$(/usr/bin/readlink "$mountpoint/Applications")" == /Applications ]] || fail "the Applications link is missing"
inside_version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$inside/Contents/Info.plist")
inside_build=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$inside/Contents/Info.plist")
inside_id=$(/usr/libexec/PlistBuddy -c 'Print MacRemuxBuildID' "$inside/Contents/Info.plist" 2>/dev/null || true)
[[ "$inside_version" == "$version" && "$inside_build" == "$build" && "$inside_id" == "$build_id" ]] \
    || fail "version or build ID differs from the app (inside: $inside_version build $inside_build $inside_id)"
# The window the person sees: the picture, the two icon places and nothing else showing (D-145).
[[ -f "$mountpoint/.DS_Store" && -f "$mountpoint/.background.tiff" ]] || fail "the window settings or background picture are missing"
[[ "$(/usr/bin/readlink "$mountpoint/Applications")" == /Applications ]] || fail "the Applications link is wrong"
extra=$(/bin/ls "$mountpoint" | /usr/bin/grep -vx -e MeedyaMuxer.app -e Applications || true)
[[ -z "$extra" ]] || fail "unexpected items show in the window: $extra"
/usr/bin/python3 -I -B -c 'import sys; sys.path.insert(0, sys.argv[2])
from ds_store import DSStore
with DSStore.open(sys.argv[1], "r") as found:
    assert tuple(found["MeedyaMuxer.app"]["Iloc"]) == (170, 200)
    assert tuple(found["Applications"]["Iloc"]) == (490, 200)
    assert found["."]["icvp"]["backgroundType"] == 2' "$mountpoint/.DS_Store" "$vendor" \
    || fail "the icon places or background are not as planned"
if [[ -e "$app/Contents/MacOS/ImagePrepare" ]]; then
    [[ -x "$inside/Contents/MacOS/ImagePrepare" ]] || fail "ImagePrepare is missing"
fi
inside_spctl=""
if [[ "$skip" == false ]]; then
    /usr/bin/codesign --verify --deep --strict "$inside" || fail "codesign --verify --deep --strict failed"
    /usr/bin/xcrun stapler validate "$inside" >/dev/null || fail "the app inside is not stapled"
    inside_assessment=$(/usr/sbin/spctl --assess --type execute -vv "$inside" 2>&1 || true)
    print -r -- "$inside_assessment"
    [[ "$inside_assessment" == *accepted* && "$inside_assessment" == *"source=Notarized Developer ID"* ]] \
        || fail "Gatekeeper did not report Notarized Developer ID for the app inside"
    inside_spctl=${${(f)inside_assessment}[(r)*source=*]}
fi
/usr/bin/hdiutil detach "$mountpoint" >/dev/null
mounted=false

# 6. Checksum and record.
(cd "$outdir" && /usr/bin/shasum -a 256 "$dmg_name" > "$dmg_name.sha256")
sha=$(/usr/bin/awk '{ print $1 }' "$dmg.sha256")
note ""
note "DMG: $dmg_name"
note "DMG notarisation status: $dmg_status"
[[ -z "$submission_id" ]] || note "DMG submission ID: $submission_id"
[[ -z "$spctl_line" ]] || note "DMG spctl: $spctl_line"
[[ -z "$inside_spctl" ]] || note "App inside the DMG, spctl: $inside_spctl"
note "DMG SHA-256: $sha"
print -r -- "$dmg"
print -r -- "SHA-256: $sha"
print -r -- "DMG status: $dmg_status"
