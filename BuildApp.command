#!/bin/zsh
set -eu

repo=${0:A:h}
sources="$repo/src"
default_destination="$repo/build/Meedya Remux Helper.app"
release_destination="$repo/build/release/Meedya Remux Helper.app"
release_build=false
if [[ "${1:-}" == --release ]]; then
    if (( $# != 1 )); then
        print -u2 'Usage: BuildApp.command --release'
        exit 1
    fi
    release_build=true
    destination="$release_destination"
    mkdir -p "${destination:h}"
else
    if [[ -z "${1:-}" ]]; then
        mkdir -p "$repo/build"
    fi
    destination=${1:-"$default_destination"}
fi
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

scratch=$(mktemp -d "${destination:h}/.mac-remux-build.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
bundle="$scratch/${destination:t}"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
if [[ "$release_build" == false ]]; then
    fdk_build=${MEEDYA_FDK_BUILD:-}
    if [[ -n "$fdk_build" ]]; then
        fdk_binary="$fdk_build/ffmpeg-fdk"
        fdk_licenses="$fdk_build/FDK Licenses"
    else
        fdk_binary="$default_destination/Contents/MacOS/ffmpeg-fdk"
        fdk_licenses="$default_destination/Contents/Resources/FDK Licenses"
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
cp "$sources"/{remux_helper.py,caption_tracks.py,embedded_captions.py,flac_removal.py,library_metadata.py,video_preservation.py,hdr_metadata.py,trickplay.py,compact_flac.c,pgs_images.c,pgs_ocr.swift,language-names.txt} \
    "$bundle/Contents/Resources/"
build_id=$(/bin/date -u +%Y%m%d-%H%M%S)
cat > "$bundle/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key><string>Meedya Remux Helper for Mac</string>
    <key>CFBundleName</key><string>Meedya Remux Helper for Mac</string>
    <key>CFBundleIdentifier</key><string>com.MeedyaSuite.RemuxHelper.Mac</string>
    <key>CFBundleExecutable</key><string>MeedyaRemuxHelper</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>30</string>
    <key>CFBundleShortVersionString</key><string>0.5.5</string>
    <key>MacRemuxBuildID</key><string>$build_id</string>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/MacRemuxHelperApp.swift" "$sources/CatalogSettings.swift" "$sources/AppIdentity.swift" -o "$bundle/Contents/MacOS/MeedyaRemuxHelper"
/usr/bin/xcrun swiftc -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/TrashOriginal.swift" -o "$bundle/Contents/MacOS/TrashOriginal"
/usr/bin/codesign --sign - "$bundle/Contents/MacOS/TrashOriginal"
if [[ "$release_build" == false ]]; then
    /usr/bin/codesign --force --sign - "$bundle/Contents/MacOS/ffmpeg-fdk"
fi
/usr/bin/codesign --sign - "$bundle"
/usr/bin/codesign --verify --deep --strict "$bundle"
cp "$sources/InstallApp.swift" "$scratch/main.swift"
/usr/bin/xcrun swiftc -swift-version 5 -module-cache-path "$scratch/cache" \
    "$scratch/main.swift" "$sources/AppIdentity.swift" -o "$scratch/install-app"
"$scratch/install-app" "$bundle" "$destination" "$install_mode"
if [[ "$release_build" == true ]]; then
    archive="${destination:h}/Meedya-Remux-Helper-macOS-$(/usr/bin/uname -m).zip"
    /usr/bin/ditto -c -k --keepParent "$destination" "$scratch/release.zip"
    /bin/mv -f -- "$scratch/release.zip" "$archive"
    print -r -- "$archive"
else
    print -r -- "$destination"
fi
