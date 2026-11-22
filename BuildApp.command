#!/bin/zsh
set -eu

repo=${0:A:h}
sources="$repo/src"
if [[ -z "${1:-}" ]]; then
    mkdir -p "$repo/build"
fi
default_destination="$repo/build/Meedya Remux Helper.app"
destination=${1:-"$default_destination"}
destination=${destination:a}
install_mode=new
if [[ "$destination" == "$default_destination" ]]; then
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
cp "$sources"/{remux_helper.py,caption_tracks.py,embedded_captions.py,flac_removal.py,library_metadata.py,video_preservation.py,trickplay.py,compact_flac.c,pgs_images.c,pgs_ocr.swift,language-names.txt} \
    "$bundle/Contents/Resources/"
build_id=$(/bin/date -u +%Y%m%d-%H%M%S)
cat > "$bundle/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key><string>Meedya Remux Helper for Mac</string>
    <key>CFBundleName</key><string>Meedya Remux Helper for Mac</string>
    <key>CFBundleIdentifier</key><string>org.meedyasuite.MacRemuxHelper</string>
    <key>CFBundleExecutable</key><string>MeedyaRemuxHelper</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>7</string>
    <key>CFBundleShortVersionString</key><string>0.4.2</string>
    <key>MacRemuxBuildID</key><string>$build_id</string>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/MacRemuxHelperApp.swift" "$sources/CatalogSettings.swift" -o "$bundle/Contents/MacOS/MeedyaRemuxHelper"
/usr/bin/xcrun swiftc -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$sources/TrashOriginal.swift" -o "$bundle/Contents/MacOS/TrashOriginal"
/usr/bin/codesign --sign - "$bundle/Contents/MacOS/TrashOriginal"
/usr/bin/codesign --sign - "$bundle"
/usr/bin/codesign --verify --deep --strict "$bundle"
/usr/bin/xcrun swiftc -swift-version 5 -module-cache-path "$scratch/cache" \
    "$sources/InstallApp.swift" -o "$scratch/install-app"
"$scratch/install-app" "$bundle" "$destination" "$install_mode"
print -r -- "$destination"
