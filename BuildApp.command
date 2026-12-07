#!/bin/zsh
# Build, sign and publish a local MeedyaMuxer app or Apple silicon release archive.
# Copyright © 2026 MWBM Partners. All rights reserved.

set -eu

# Resolve source paths relative to this script so Finder and Terminal launches agree.
repo=${0:A:h}
sources="$repo/src"
default_destination="$repo/build/MeedyaMuxer.app"
release_destination="$repo/build/release/MeedyaMuxer.app"
# Signing with the same certificate each time lets macOS keep Keychain permission across updates.
# Without a Developer ID certificate the app is signed ad hoc. MEEDYA_SIGN_IDENTITY overrides the choice.
sign_identity=${MEEDYA_SIGN_IDENTITY:-$(/usr/bin/security find-identity -v -p codesigning \
    | /usr/bin/awk '/"Developer ID Application:/ { print $2; exit }')}
if [[ -z "$sign_identity" ]]; then
    sign_identity=-
    print 'No Developer ID certificate found. Signing ad hoc, so Keychain permission will not carry over.'
fi
sign=(/usr/bin/codesign --sign "$sign_identity")
if [[ "$sign_identity" != - ]]; then
    # Every program and library in the app is signed with the hardened runtime, which Apple's notarisation needs (D-095).
    sign+=(--options runtime)
    if [[ "${1:-}" != --release ]]; then
        # Local builds work offline. Release builds keep Apple's secure timestamp.
        sign+=(--timestamp=none)
    else
        sign+=(--timestamp)
    fi
fi
# Local builds can reuse a private FDK build. Release archives use external FFmpeg.
release_build=false
if [[ "${1:-}" == --release ]]; then
    if (( $# != 1 )); then
        print -u2 'Usage: BuildApp.command --release'
        exit 1
    fi
    # Stand-in tools (tests) would let a release record a notarisation that never happened (#206).
    if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then
        print -u2 'MEEDYA_TOOL_DIR is set, which makes the notarisation step use stand-in tools. Unset it for a release build.'
        exit 1
    fi
    # The test switch of tools/make_dmg.zsh would let a release ship a DMG that was never notarised (D-135).
    if [[ -n "${MEEDYA_DMG_TEST_SKIP_NOTARISATION:-}" ]]; then
        print -u2 'MEEDYA_DMG_TEST_SKIP_NOTARISATION is for tests only. Unset it for a release build.'
        exit 1
    fi
    release_build=true
    # The bundled language registry's date is printed; one over 180 days old is a reminder to run
    # tools/update_language_registry.py (the build never downloads anything).
    registry_date=$(/usr/bin/sed -n '1s/^File-Date: //p' "$sources/language-subtag-registry.txt")
    print "Language registry (IANA) File-Date: ${registry_date:-unknown}"
    registry_seconds=$(/bin/date -j -f '%Y-%m-%d' "${registry_date:-1970-01-01}" +%s 2>/dev/null || print 0)
    if (( $(/bin/date +%s) - registry_seconds > 180 * 86400 )); then
        print -u2 "WARNING: the bundled language registry is over 180 days old. Run tools/update_language_registry.py."
    fi
    destination="$release_destination"
    mkdir -p "${destination:h}"
else
    if [[ -z "${1:-}" ]]; then
        mkdir -p "$repo/build"
    fi
    destination=${1:-"$default_destination"}
fi
# Only the two conventional locations allow replacing an existing app.
destination=${destination:a}
install_mode=new
if [[ "$destination" == "$default_destination" ||
      ( "$release_build" == true && "$destination" == "$release_destination" ) ]]; then
    install_mode=replace
fi
if [[ "$destination" != *.app || -L "$destination" ||
      ( "$install_mode" == new && -e "$destination" ) ]]; then
    print -u2 "Choose an unused .app destination or use the standard build path."
    exit 1
fi

# Create the stage beside the destination so publication can use a same-volume replace.
scratch=$(mktemp -d "${destination:h}/.mac-remux-build.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
bundle="$scratch/${destination:t}"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
hdr_notices="$bundle/Contents/Resources/HDR Tool Notices"
mkdir -p "$hdr_notices"
# Bundle only HDR executables whose runtime libraries are supplied by macOS.
for hdr_tool in dovi_tool hdr10plus_tool; do
    if ! hdr_prefix=$(brew --prefix "$hdr_tool") ||
       [[ ! -x "$hdr_prefix/bin/$hdr_tool" || ! -s "$hdr_prefix/LICENSE" ]]; then
        print -u2 "Install the build dependencies with: brew install dovi_tool hdr10plus_tool"
        exit 1
    fi
    hdr_binary="$bundle/Contents/MacOS/$hdr_tool"
    cp -L "$hdr_prefix/bin/$hdr_tool" "$hdr_binary"
    /usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$hdr_binary"
    if ! /usr/bin/otool -L "$hdr_binary" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }'; then
        print -u2 "$hdr_tool depends on libraries outside macOS and cannot be bundled as-is."
        exit 1
    fi
    cp "$hdr_prefix/LICENSE" "$hdr_notices/$hdr_tool-LICENSE.txt"
    if [[ -s "$hdr_prefix/sbom.spdx.json" ]]; then
        cp "$hdr_prefix/sbom.spdx.json" "$hdr_notices/$hdr_tool.spdx.json"
    fi
    "${sign[@]}" --force "$hdr_binary"
    "$hdr_binary" --version
done
# Prefer the explicit staging payload, then reuse the packaged MediaInfo binary and notice.
mediainfo_stage=${MEEDYA_MEDIAINFO_BUILD:-}
if [[ -n "$mediainfo_stage" ]]; then
    mediainfo_binary="$mediainfo_stage/mediainfo"
    mediainfo_notice="$mediainfo_stage/License.html"
else
    mediainfo_binary="$default_destination/Contents/MacOS/mediainfo"
    mediainfo_notice="$default_destination/Contents/Resources/MediaInfo Notices/License.html"
fi
if [[ ! -x "$mediainfo_binary" || ! -s "$mediainfo_notice" ]]; then
    print -u2 "Prepare the official MediaInfo CLI and licence and set MEEDYA_MEDIAINFO_BUILD. See README.md."
    exit 1
fi
mediainfo_target="$bundle/Contents/MacOS/mediainfo"
cp -L "$mediainfo_binary" "$mediainfo_target"
/usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$mediainfo_target"
mediainfo_links=$(/usr/bin/otool -L "$mediainfo_target")
if ! /usr/bin/awk '/^[[:space:]]/ && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }' <<< "$mediainfo_links"; then
    print -u2 "MediaInfo must use only macOS libraries. Use the standalone MediaArea CLI."
    exit 1
fi
mkdir -p "$bundle/Contents/Resources/MediaInfo Notices"
cp "$mediainfo_notice" "$bundle/Contents/Resources/MediaInfo Notices/License.html"
"${sign[@]}" --force "$mediainfo_target"
"$mediainfo_target" --version
# Bundle the pinned MKVToolNix programs (D-059). The payload is the official macOS build of MKVToolNix, whose
# command-line programs sit beside a libs folder holding Qt Core. MEEDYA_MKVTOOLNIX_BUILD names that folder
# (the Contents/MacOS folder of the official MKVToolNix app); without it the installed official app is read.
# Nothing in the payload is changed, moved or deleted: files are only read and copied.
mkv_notes="$sources/../third_party/mkvtoolnix"
mkv_stage=${MEEDYA_MKVTOOLNIX_BUILD:-/Applications/MKVToolNix.app/Contents/MacOS}
mkv_pin=$(<"$mkv_notes/VERSION")
mkv_target="$bundle/Contents/MacOS/mkvtoolnix"
mkdir -p "$mkv_target/libs" "$bundle/Contents/Resources/MKVToolNix Notices"
for mkv_file in mkvmerge mkvpropedit mkvextract; do
    if [[ ! -x "$mkv_stage/$mkv_file" ]]; then
        print -u2 "MKVToolNix $mkv_pin is needed: $mkv_stage/$mkv_file was not found. Install the official MKVToolNix app or set MEEDYA_MKVTOOLNIX_BUILD. See README.md."
        exit 1
    fi
done
mkv_core=$(/bin/ls "$mkv_stage"/libs/libQt6Core.6.*.*.dylib 2>/dev/null | /usr/bin/head -n 1)
if [[ -z "$mkv_core" || ! -f "$mkv_core" ]]; then
    print -u2 "MKVToolNix needs libs/libQt6Core in $mkv_stage."
    exit 1
fi
# The programs must be the ones the project signed, and must match the pinned checksums, before they are re-signed.
# They must also be signed by the MKVToolNix project's own Developer ID (its team identifier is recorded in
# third_party/mkvtoolnix/TEAM_ID and NOTICE.txt), so a copy signed by anyone else stops the build (#183, D-106).
mkv_team=$(<"$mkv_notes/TEAM_ID")
mkv_requirement="anchor apple generic and certificate leaf[subject.OU] = \"$mkv_team\""
for mkv_file in mkvmerge mkvpropedit mkvextract; do
    /usr/bin/codesign --verify --strict "$mkv_stage/$mkv_file"
    if ! /usr/bin/codesign --verify --strict -R="$mkv_requirement" "$mkv_stage/$mkv_file"; then
        print -u2 "$mkv_file was not signed by the MKVToolNix project (team $mkv_team). Use the official $mkv_pin download."
        exit 1
    fi
    /usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$mkv_stage/$mkv_file"
done
/usr/bin/codesign --verify --strict "$mkv_core"
if ! /usr/bin/codesign --verify --strict -R="$mkv_requirement" "$mkv_core"; then
    print -u2 "Qt Core was not signed by the MKVToolNix project (team $mkv_team). Use the official $mkv_pin download."
    exit 1
fi
mkv_sums=$(/usr/bin/awk '{ print $1 "  " $2 }' "$mkv_notes/SHA256SUMS")
mkv_seen=$( ( cd "$mkv_stage" && /usr/bin/shasum -a 256 mkvmerge mkvpropedit mkvextract "libs/${mkv_core:t}" ) | /usr/bin/awk '{ print $1 "  " $2 }' )
if [[ "$mkv_seen" != "$mkv_sums" ]]; then
    print -u2 "The MKVToolNix files do not match third_party/mkvtoolnix/SHA256SUMS. Use the official $mkv_pin download."
    exit 1
fi
# Only now is a staged program run, after its signature and checksum were checked (#183).
mkv_version=$("$mkv_stage/mkvmerge" --version | /usr/bin/awk '{ sub(/^v/, "", $2); print $2; exit }')
if [[ "$mkv_version" != "$mkv_pin" ]]; then
    print -u2 "MKVToolNix $mkv_version was found but $mkv_pin is pinned (third_party/mkvtoolnix/VERSION). Update the pin, SHA256SUMS and NOTICE.txt together."
    exit 1
fi
# Only macOS libraries and the Qt Core library that is copied beside the programs may be used.
for mkv_file in "$mkv_stage/mkvmerge" "$mkv_stage/mkvpropedit" "$mkv_stage/mkvextract" "$mkv_core"; do
    if ! /usr/bin/otool -L "$mkv_file" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// && $1 !~ /^@executable_path\/libs\/libQt6Core/ && $1 !~ /^@rpath\/libQt6Core/ { exit 1 }'; then
        print -u2 "${mkv_file:t} depends on libraries that are not part of macOS or Qt Core."
        exit 1
    fi
done
# The programs must not import Qt's JSON, CBOR or XML reader code, which is where the Qt faults fixed after the
# bundled Qt Core were (D-118). The check reads symbol names only and runs nothing.
if ! /usr/bin/python3 -I "$sources/../tools/audit-checks/check_mkvtoolnix_qt_imports.py" "$mkv_stage/mkvmerge" "$mkv_stage/mkvpropedit" "$mkv_stage/mkvextract"; then
    print -u2 "A MKVToolNix program imports Qt JSON, CBOR or XML reader code (D-118). Use an official release that does not."
    exit 1
fi
for mkv_file in mkvmerge mkvpropedit mkvextract; do
    cp -L "$mkv_stage/$mkv_file" "$mkv_target/$mkv_file"
done
# The programs look for @executable_path/libs/libQt6Core.6.dylib, so the library takes that name.
cp -L "$mkv_core" "$mkv_target/libs/libQt6Core.6.dylib"
for mkv_file in "$mkv_target/libs/libQt6Core.6.dylib" "$mkv_target"/mkv{merge,propedit,extract}; do
    "${sign[@]}" --force "$mkv_file"
done
"$mkv_target/mkvmerge" --version
cp "$mkv_notes/COPYING" "$mkv_notes/NOTICE.txt" "$bundle/Contents/Resources/MKVToolNix Notices/"
# Keep the FDK-enabled binary and its licences in the local build only.
if [[ "$release_build" == false ]]; then
    fdk_build=${MEEDYA_FDK_BUILD:-}
    if [[ -n "$fdk_build" ]]; then
        fdk_binary="$fdk_build/ffmpeg-fdk"
        fdk_licenses="$fdk_build/FDK Licenses"
    else
        fdk_app="$default_destination"
        if [[ ! -x "$fdk_app/Contents/MacOS/ffmpeg-fdk" ]]; then
            fdk_app="$repo/build/Meedya Remux Helper.app"
        fi
        fdk_binary="$fdk_app/Contents/MacOS/ffmpeg-fdk"
        fdk_licenses="$fdk_app/Contents/Resources/FDK Licenses"
    fi
    if [[ ! -x "$fdk_binary" || ! -d "$fdk_licenses" ]]; then
        print -u2 'Build the FDK encoder first and set MEEDYA_FDK_BUILD. See README.md.'
        exit 1
    fi
    encoder_help=$("$fdk_binary" -hide_banner -h encoder=libfdk_aac)
    if [[ "$encoder_help" != *'Encoder libfdk_aac ['* ]]; then
        print -u2 'The supplied FFmpeg executable does not support libfdk_aac.'
        exit 1
    fi
    cp "$fdk_binary" "$bundle/Contents/MacOS/ffmpeg-fdk"
    cp -R "$fdk_licenses" "$bundle/Contents/Resources/"
fi
# Copy the worker and its helper scripts into the app’s resource directory.
<<<<<<< HEAD
cp "$sources"/{remux_helper.py,audio_flags.py,flac_streaminfo.py,mp4_audio_boxes.py,pgs_sets.py,remux_trim.py,trim_attachments.py,caption_tracks.py,embedded_captions.py,flac_removal.py,library_metadata.py,video_preservation.py,hdr_metadata.py,trickplay.py,media_analysis.py,job_control.py,leftovers.py,audio_export.py,plain_copy.py,properties_model.py,properties_read.py,properties_ours.py,inventory.py,job_progress.py,join_space.py,output_names.py,loss_items.py,recording_details.py,ffmpeg_choice.py,exact_starts.py,exact_sections.py,mp4_edits.py,web_optimised.py,chapters.py,chapter_files.py,chapter_save.py,chapter_sound.py,chapter_mp4.py,chapter_pictures.py,image_rules.py,svg_clean.py,lead_in_checks.py,lossless.py,matroska_details.py,matroska_keep.py,auro_detect.py,picture_shapes.py,ts_segments.py,safe_xml.py,damaged_input.py,broadcast_guide.py,compact_flac.c,pgs_images.c,pgs_ocr.swift,language-names.txt,language_tags.py,language-subtag-registry.txt,iso-639-2.txt} \
=======
cp "$sources"/{remux_helper.py,caption_tracks.py,catalog_lookup.py,embedded_captions.py,flac_removal.py,library_metadata.py,video_preservation.py,hdr_metadata.py,trickplay.py,media_analysis.py,job_control.py,leftovers.py,audio_export.py,plain_copy.py,inventory.py,job_progress.py,join_space.py,output_names.py,loss_items.py,recording_details.py,exact_starts.py,exact_sections.py,mp4_edits.py,web_optimised.py,chapters.py,chapter_files.py,chapter_save.py,chapter_sound.py,chapter_mp4.py,chapter_pictures.py,image_rules.py,svg_clean.py,lead_in_checks.py,lossless.py,matroska_details.py,matroska_keep.py,auro_detect.py,picture_shapes.py,ts_segments.py,safe_xml.py,damaged_input.py,broadcast_guide.py,compact_flac.c,pgs_images.c,pgs_ocr.swift,language-names.txt,language_tags.py,language-subtag-registry.txt,iso-639-2.txt} \
>>>>>>> origin/feature/metadata-lookups
    "$bundle/Contents/Resources/"
# Credit and licences for the Auro-3D detection code that auro_detect.py was rewritten from.
mkdir -p "$bundle/Contents/Resources/Auro-3D Detection Notices"
cp "$sources/../third_party/auro3d/NOTICE.txt" "$bundle/Contents/Resources/Auro-3D Detection Notices/"
# The in-app guide is the repository's user guide.
cp "$sources/../docs/USER_GUIDE.md" "$bundle/Contents/Resources/"
if ! command -v rsvg-convert >/dev/null; then
    print -u2 "Install the icon build dependency with: brew install librsvg"
    exit 1
fi
icon_source="$sources/MeedyaMuxer.svg"
/usr/bin/python3 "$sources/build_app_icon.py" "$icon_source" "$bundle/Contents/Resources/MeedyaMuxer.icns"
cp "$icon_source" "$bundle/Contents/Resources/"
rsvg-convert -w 192 "$sources/TMDB-Approved.svg" -o "$bundle/Contents/Resources/TMDB-Approved.png"
# Use a UTC timestamp so the app title and logs identify the exact build.
build_id=$(/bin/date -u +%Y%m%d-%H%M%S)
cat > "$bundle/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key><string>MeedyaMuxer</string>
    <key>CFBundleName</key><string>MeedyaMuxer</string>
    <key>CFBundleIdentifier</key><string>com.MeedyaSuite.MeedyaMuxer</string>
    <key>CFBundleExecutable</key><string>MeedyaMuxer</string>
    <key>CFBundleIconFile</key><string>MeedyaMuxer.icns</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>71</string>
    <key>CFBundleShortVersionString</key><string>0.23.0</string>
    <key>MacRemuxBuildID</key><string>$build_id</string>
    <key>CFBundleDocumentTypes</key>
    <array>
        <dict>
            <key>CFBundleTypeName</key><string>Media file</string>
            <key>CFBundleTypeRole</key><string>Viewer</string>
            <key>LSHandlerRank</key><string>Alternate</string>
            <key>CFBundleTypeExtensions</key>
            <array><string>mkv</string><string>mp4</string><string>m4v</string><string>mov</string><string>mk3d</string><string>webm</string><string>ogv</string><string>mpg</string><string>mpeg</string><string>vob</string><string>ts</string><string>m2ts</string><string>mts</string><string>avi</string><string>wmv</string><string>asf</string><string>flv</string><string>3gp</string><string>3g2</string><string>mxf</string><string>h264</string><string>264</string><string>avc</string><string>h265</string><string>265</string><string>hevc</string><string>m2v</string><string>m1v</string><string>m4a</string><string>m4b</string><string>qta</string><string>mka</string><string>weba</string><string>mp3</string><string>mp2</string><string>mpa</string><string>aac</string><string>ac3</string><string>eac3</string><string>ec3</string><string>ac4</string><string>dts</string><string>dtshd</string><string>thd</string><string>truehd</string><string>mlp</string><string>flac</string><string>wav</string><string>aif</string><string>aiff</string><string>caf</string><string>wma</string><string>ogg</string><string>oga</string><string>opus</string><string>vorbis</string><string>tta</string><string>w64</string><string>rf64</string><string>bwf</string><string>m2t</string><string>tp</string><string>trp</string><string>evo</string><string>evob</string><string>mod</string><string>tod</string><string>vro</string><string>wtv</string><string>f4v</string><string>divx</string><string>dv</string><string>nut</string><string>ivf</string><string>obu</string><string>av1</string></array>
        </dict>
    </array>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>NSAppleEventsUsageDescription</key><string>MeedyaMuxer asks System Events to put the Mac to sleep, restart it or shut it down when every queued job has finished, only if you chose that in Settings.</string>
</dict>
</plist>
PLIST
# Build the Swift UI and the separately invoked system Trash helper.
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
<<<<<<< HEAD
    "$sources/MacRemuxHelperApp.swift" "$sources/CatalogSettings.swift" "$sources/AppIdentity.swift" "$sources/TrimPlayer.swift" "$sources/HelpGuide.swift" "$sources/LossNotice.swift" "$sources/CompanionPlans.swift" "$sources/ChapterModel.swift" "$sources/ChapterPlayer.swift" "$sources/ChapterEditor.swift" "$sources/ChapterPictures.swift" "$sources/ResizableSheet.swift" "$sources/SettingsStore.swift" "$sources/PaneSplit.swift" "$sources/InstallPlace.swift" "$sources/OutputName.swift" "$sources/OutputNameViews.swift" "$sources/ProgressEstimate.swift" "$sources/ProgressViews.swift" "$sources/OutputPump.swift" "$sources/WorkerText.swift" "$sources/CompletionAction.swift" "$sources/PropertiesModel.swift" "$sources/PropertiesView.swift" "$sources/PropertiesReading.swift" "$sources/FormatBadge.swift" "$sources/PropertiesTextView.swift" "$sources/SettingsLayout.swift" "$sources/MainWindowLayout.swift" -o "$bundle/Contents/MacOS/MeedyaMuxer"
=======
    "$sources/MacRemuxHelperApp.swift" "$sources/CatalogSettings.swift" "$sources/CatalogChoices.swift" "$sources/AppIdentity.swift" "$sources/TrimPlayer.swift" "$sources/HelpGuide.swift" "$sources/LossNotice.swift" "$sources/CompanionPlans.swift" "$sources/ChapterModel.swift" "$sources/ChapterPlayer.swift" "$sources/ChapterEditor.swift" "$sources/ChapterPictures.swift" "$sources/ResizableSheet.swift" "$sources/SettingsStore.swift" "$sources/PaneSplit.swift" "$sources/InstallPlace.swift" "$sources/OutputName.swift" "$sources/OutputNameViews.swift" "$sources/ProgressEstimate.swift" "$sources/ProgressViews.swift" "$sources/OutputPump.swift" "$sources/CompletionAction.swift" -o "$bundle/Contents/MacOS/MeedyaMuxer"
>>>>>>> origin/feature/metadata-lookups
/usr/bin/xcrun swiftc -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/TrashOriginal.swift" -o "$bundle/Contents/MacOS/TrashOriginal"
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/AppleAudioCopy.swift" -o "$bundle/Contents/MacOS/AppleAudioCopy"
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/apple_decode_check.swift" -o "$bundle/Contents/MacOS/AppleDecodeCheck"
# The picture helper: reads one picture file in its own process, shrinking it while it decodes (D-131).
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/image_prepare.swift" -o "$bundle/Contents/MacOS/ImagePrepare"
"${sign[@]}" --force "$bundle/Contents/MacOS/AppleDecodeCheck"
"${sign[@]}" --force "$bundle/Contents/MacOS/ImagePrepare"
"${sign[@]}" --force "$bundle/Contents/MacOS/AppleAudioCopy"
"${sign[@]}" "$bundle/Contents/MacOS/TrashOriginal"
if [[ "$release_build" == false ]]; then
    "${sign[@]}" --force "$bundle/Contents/MacOS/ffmpeg-fdk"
fi
# Sign the complete bundle after adding its helper executables and resources.
"${sign[@]}" --entitlements "$sources/MeedyaMuxer.entitlements" "$bundle"
/usr/bin/codesign --verify --deep --strict "$bundle"
if [[ "$sign_identity" != - ]]; then
    # Every program and library, and the app itself, must carry the hardened runtime flag (D-095).
    hardened=0
    while IFS= read -r -d '' item; do
        if /usr/bin/file -b "$item" | /usr/bin/grep -q 'Mach-O'; then
            if ! /usr/bin/codesign -dv --verbose=4 "$item" 2>&1 | /usr/bin/grep -q '^CodeDirectory.*flags=.*(.*runtime'; then
                print -u2 "${item#$bundle/} is not signed with the hardened runtime."
                exit 1
            fi
            hardened=$((hardened + 1))
        fi
    done < <(/usr/bin/find "$bundle" -type f -print0)
    if ! /usr/bin/codesign -dv --verbose=4 "$bundle" 2>&1 | /usr/bin/grep -q '^CodeDirectory.*flags=.*(.*runtime'; then
        print -u2 "The app itself is not signed with the hardened runtime."
        exit 1
    fi
    print "Hardened runtime confirmed on $hardened program(s) and library file(s), and on the app."
fi
# Notarise the signed release app and staple the ticket, when a notarytool profile is configured (D-095).
notary_record="$scratch/notarisation.txt"
if [[ "$release_build" == true ]]; then
    if [[ "$sign_identity" == - ]]; then
        print 'NOT NOTARISED: this build is signed ad hoc (no Developer ID certificate), which Apple cannot notarise.'
        print 'MeedyaMuxer: NOT NOTARISED (signed ad hoc)' > "$notary_record"
    else
        "$repo/tools/notarize_release.zsh" --bundle "$bundle" --record "$notary_record"
    fi
fi
# Use the signed-bundle publication helper after verification succeeds.
cp "$sources/InstallApp.swift" "$scratch/main.swift"
/usr/bin/xcrun swiftc -swift-version 5 -module-cache-path "$scratch/cache" \
    "$scratch/main.swift" "$sources/AppIdentity.swift" -o "$scratch/install-app"
"$scratch/install-app" "$bundle" "$destination" "$install_mode"
if [[ "$release_build" == true ]]; then
    archive="${destination:h}/MeedyaMuxer-macOS-$(/usr/bin/uname -m).zip"
    /usr/bin/ditto -c -k --keepParent "$destination" "$scratch/release.zip"
    /bin/mv -f -- "$scratch/release.zip" "$archive"
    # The result of the notarisation (or the fact that there was none) is kept beside the archive.
    /bin/cp -f -- "$notary_record" "${archive:r}-notarisation.txt"
    /usr/bin/head -n 3 "$notary_record"
    print -r -- "$archive"
    # The DMG is what is published (D-135). It is made from the stapled app, notarised and stapled itself, and the app inside is
    # checked. An app that is not notarised (ad hoc, or no profile) gets no DMG.
    if /usr/bin/grep -q '^Notarisation status: Accepted' "$notary_record"; then
        "$repo/tools/make_dmg.zsh" "$destination" "${destination:h}" --record "${archive:r}-notarisation.txt" --release
    else
        print 'No DMG made: the app is not notarised, so there is nothing that could be published.'
    fi
else
    print -r -- "$destination"
fi
