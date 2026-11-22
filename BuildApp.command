#!/bin/zsh
set -eu

repo=${0:A:h}
destination=${1:-"$repo/Meedya Remux Helper.app"}
destination=${destination:a}
if [[ "$destination" != *.app || -e "$destination" || -L "$destination" ]]; then
    print -u2 "Choose a new .app destination. Existing files are kept."
    exit 1
fi

scratch=$(mktemp -d "${destination:h}/.mac-remux-build.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
bundle="$scratch/${destination:t}"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
cp "$repo"/{remux_helper.py,caption_tracks.py,flac_removal.py,library_metadata.py,video_preservation.py,trickplay.py,compact_flac.c,pgs_images.c,pgs_ocr.swift,language-names.txt} \
    "$bundle/Contents/Resources/"
cat > "$bundle/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key><string>Meedya Remux Helper for Mac</string>
    <key>CFBundleName</key><string>Meedya Remux Helper for Mac</string>
    <key>CFBundleIdentifier</key><string>org.meedyasuite.MacRemuxHelper</string>
    <key>CFBundleExecutable</key><string>MeedyaRemuxHelper</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>CFBundleShortVersionString</key><string>0.1</string>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$repo/MacRemuxHelperApp.swift" -o "$bundle/Contents/MacOS/MeedyaRemuxHelper"
/usr/bin/xcrun swiftc -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$repo/TrashOriginal.swift" -o "$bundle/Contents/MacOS/TrashOriginal"
/usr/bin/codesign --sign - "$bundle/Contents/MacOS/TrashOriginal"
/usr/bin/codesign --sign - "$bundle"
/bin/mv -n "$bundle" "$destination"
if [[ -d "$bundle" ]]; then
    print -u2 "The destination appeared during the build."
    exit 1
fi
print -r -- "$destination"
