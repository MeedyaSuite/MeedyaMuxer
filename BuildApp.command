#!/bin/zsh
# Build, sign and publish a local MeedyaMuxer app or Apple silicon release archive.
# Copyright © 2026 MWBM Partners. All rights reserved.

# Stop at the first failing command (-e) and treat use of an unset variable as an error (-u), so a half-made app is never published.
set -eu

# Resolve source paths relative to this script so Finder and Terminal launches agree.
# zsh expansion: ${0:A:h} is this script's absolute path (:A) with the file name removed (:h), whatever the current folder is.
repo=${0:A:h}
# Folder holding the Python, Swift and C sources that are copied or compiled into the app.
sources="$repo/src"
# The Swift app, the Mac helper programs, entitlements and icons live in src/apple; the Python worker, its C files and shared data live in src/engine (D-440, docs/LAYOUT.md).
apple_src="$sources/apple"
engine_src="$sources/engine"
# Where an ordinary local build is written.
default_destination="$repo/build/MeedyaMuxer.app"
# Where a release build is written before it is zipped and turned into a DMG.
release_destination="$repo/build/release/MeedyaMuxer.app"
# The private "plus" copy: a local build with the encoders that may not be distributed (FDK AAC). It is made after
# every standard build, replaces the one before it, and is never published (D-333).
plus_destination="$repo/build/release/MeedyaMuxerPlus/MeedyaMuxer.app"
# Signing with the same certificate each time lets macOS keep Keychain permission across updates.
# Without a Developer ID certificate the app is signed ad hoc. MEEDYA_SIGN_IDENTITY overrides the choice.
# Use MEEDYA_SIGN_IDENTITY if set; otherwise ask the keychain for valid code-signing identities and let awk print the hash of the first 'Developer ID Application' one, then stop (exit).
sign_identity=${MEEDYA_SIGN_IDENTITY:-$(/usr/bin/security find-identity -v -p codesigning \
    | /usr/bin/awk '/"Developer ID Application:/ { print $2; exit }')}
# No certificate found: fall back to ad hoc signing.
if [[ -z "$sign_identity" ]]; then
    # codesign treats the identity '-' as ad hoc (no certificate).
    sign_identity=-
    # Warn the person, because an ad hoc app loses its Keychain permission on every update.
    print 'No Developer ID certificate found. Signing ad hoc, so Keychain permission will not carry over.'
fi
# zsh array holding the codesign command; extra options are added below and it is run as "${sign[@]}" ...
sign=(/usr/bin/codesign --sign "$sign_identity")
# Hardened runtime and timestamps only apply to real certificates, not ad hoc signing.
if [[ "$sign_identity" != - ]]; then
    # Every program and library in the app is signed with the hardened runtime, which Apple's notarisation needs (D-095).
    # Append the hardened runtime option (needed for notarisation).
    sign+=(--options runtime)
    # ${1:-} is the first argument or empty; any argument other than --release means a local build.
    if [[ "${1:-}" != --release ]]; then
        # Local builds work offline. Release builds keep Apple's secure timestamp.
        # No secure timestamp: avoids contacting Apple's timestamp server.
        sign+=(--timestamp=none)
    # Release build: ask Apple's timestamp server for a secure timestamp, which notarisation requires.
    else
        sign+=(--timestamp)
    fi
fi
# Local builds can reuse a private FDK build. Release archives use external FFmpeg.
# Flag set to true only for --release.
release_build=false
# Release build.
if [[ "${1:-}" == --release ]]; then
    # --release must be the only argument.
    if (( $# != 1 )); then
        # Print the usage text on standard error (-u2).
        print -u2 'Usage: BuildApp.command --release'
        # Abort with a failure status.
        exit 1
    fi
    # Stand-in tools (tests) would let a release record a notarisation that never happened (#206).
    # MEEDYA_TOOL_DIR swaps in stand-in tools for tests, which must never happen in a release.
    if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then
        # Explain the refusal.
        print -u2 'MEEDYA_TOOL_DIR is set, which makes the notarisation step use stand-in tools. Unset it for a release build.'
        # Abort.
        exit 1
    fi
    # The test switch of tools/make_dmg.zsh would let a release ship a DMG that was never notarised (D-135).
    # Test-only switch that skips DMG notarisation; refuse it for a release.
    if [[ -n "${MEEDYA_DMG_TEST_SKIP_NOTARISATION:-}" ]]; then
        # Explain the refusal.
        print -u2 'MEEDYA_DMG_TEST_SKIP_NOTARISATION is for tests only. Unset it for a release build.'
        # Abort.
        exit 1
    fi
    # From here on the script knows this is a release.
    release_build=true
    # The bundled language registry's date is printed; one over 180 days old is a reminder to run
    # tools/update_language_registry.py (the build never downloads anything).
    # Read the date from the first line ('File-Date: ...') of the bundled IANA language registry; sed -n with 'p' prints only that line.
    registry_date=$(/usr/bin/sed -n '1s/^File-Date: //p' "$engine_src/language-subtag-registry.txt")
    # Show the registry date in the build output.
    print "Language registry (IANA) File-Date: ${registry_date:-unknown}"
    # Convert the date to seconds since 1970 with BSD date (-j: do not set the clock, -f: input format); 0 if it cannot be read.
    registry_seconds=$(/bin/date -j -f '%Y-%m-%d' "${registry_date:-1970-01-01}" +%s 2>/dev/null || print 0)
    # Arithmetic test: is the registry more than 180 days (180 * 86400 seconds) old?
    if (( $(/bin/date +%s) - registry_seconds > 180 * 86400 )); then
        # Only a warning: the build goes on.
        print -u2 "WARNING: the bundled language registry is over 180 days old. Run tools/update_language_registry.py."
    fi
    # Release builds always go to the release path.
    destination="$release_destination"
    # Create the release folder (:h is the folder part of the path).
    mkdir -p "${destination:h}"
# Local build.
else
    # No destination argument given.
    if [[ -z "${1:-}" ]]; then
        # Create the default build folder.
        mkdir -p "$repo/build"
    fi
    # Use the argument as the destination, or the default path.
    destination=${1:-"$default_destination"}
    # The plus copy's folder is made on first use.
    if [[ "${destination:a}" == "$plus_destination" ]]; then
        mkdir -p "${destination:a:h}"
    fi
fi
# Only the two conventional locations allow replacing an existing app.
# Make the destination an absolute path (:a), so the checks below compare like with like.
destination=${destination:a}
# By default the destination must not exist yet.
install_mode=new
# The two standard paths may be replaced in place.
if [[ "$destination" == "$default_destination" ||
      ( "$release_build" == true && "$destination" == "$release_destination" ) ||
      ( "$release_build" == false && "$destination" == "$plus_destination" ) ]]; then
    # Allow replacing an existing app at a standard path.
    install_mode=replace
fi
# Refuse a destination that is not a .app, is a symbolic link, or already exists when only new ones are allowed.
if [[ "$destination" != *.app || -L "$destination" ||
      ( "$install_mode" == new && -e "$destination" ) ]]; then
    # Explain the refusal.
    print -u2 "Choose an unused .app destination or use the standard build path."
    # Abort.
    exit 1
fi

# Create the stage beside the destination so publication can use a same-volume replace.
# Make a private working folder next to the destination (same volume, so the final replace is one atomic move).
scratch=$(mktemp -d "${destination:h}/.mac-remux-build.XXXXXXXX")
# Delete the working folder when the script ends, whether it succeeded or failed.
trap 'rm -rf -- "$scratch"' EXIT
# The app is built here first; :t is the file-name part of the destination.
bundle="$scratch/${destination:t}"
# Create the standard macOS app folders for programs and resources.
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
# Where licences of the bundled HDR tools go.
hdr_notices="$bundle/Contents/Resources/HDR Tool Notices"
# Create it.
mkdir -p "$hdr_notices"
# Bundle only HDR executables whose runtime libraries are supplied by macOS.
# Bundle each HDR tool: copy it, check it, sign it.
for hdr_tool in dovi_tool hdr10plus_tool; do
    # Ask Homebrew where the tool is installed; fail if it is not installed or has no executable or licence file.
    if ! hdr_prefix=$(brew --prefix "$hdr_tool") ||
       [[ ! -x "$hdr_prefix/bin/$hdr_tool" || ! -s "$hdr_prefix/LICENSE" ]]; then
        # Tell the person how to install them.
        print -u2 "Install the build dependencies with: brew install dovi_tool hdr10plus_tool"
        # Abort.
        exit 1
    fi
    # Path of the copy inside the app.
    hdr_binary="$bundle/Contents/MacOS/$hdr_tool"
    # Copy the real file (-L follows Homebrew's symbolic link).
    cp -L "$hdr_prefix/bin/$hdr_tool" "$hdr_binary"
    # Fail unless the program contains code for this Mac's CPU (uname -m).
    /usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$hdr_binary"
    # List the libraries the program loads; awk exits 1 if any is outside /usr/lib or /System/Library, because only macOS-supplied libraries can be relied on.
    if ! /usr/bin/otool -L "$hdr_binary" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }'; then
        # Explain the refusal.
        print -u2 "$hdr_tool depends on libraries outside macOS and cannot be bundled as-is."
        # Abort.
        exit 1
    fi
    # Ship the licence with the program.
    cp "$hdr_prefix/LICENSE" "$hdr_notices/$hdr_tool-LICENSE.txt"
    # -s: the file exists and is not empty. The software bill of materials is optional.
    if [[ -s "$hdr_prefix/sbom.spdx.json" ]]; then
        # Copy it too.
        cp "$hdr_prefix/sbom.spdx.json" "$hdr_notices/$hdr_tool.spdx.json"
    fi
    # Sign the copy, replacing any signature it had (--force).
    "${sign[@]}" --force "$hdr_binary"
    # Run the signed program once as a smoke test and show its version.
    "$hdr_binary" --version
done
# The helper that seals and opens the chapter-analysis summary (D-389). It is built from MeedyaSuite-core's Rust code, with the
# key that is kept outside the repository, and MEEDYA_ANALYSIS_HELPER_BUILD names the finished program. Without the variable the
# build still works: the app then has no helper and the "Keep a summary" feature reports that and does nothing.
analysis_helper=${MEEDYA_ANALYSIS_HELPER_BUILD:-}
# A path was given.
if [[ -n "$analysis_helper" ]]; then
    # It must be a runnable file; anything else is a mistake that would silently ship an app without the feature.
    if [[ ! -x "$analysis_helper" || -d "$analysis_helper" ]]; then
        # Explain the refusal.
        print -u2 "MEEDYA_ANALYSIS_HELPER_BUILD must name a built meedya-analysis-block program."
        # Abort.
        exit 1
    fi
    # Path of the copy inside the app, beside the other bundled tools.
    helper_binary="$bundle/Contents/MacOS/meedya-analysis-block"
    # Copy the real file (-L follows a link).
    cp -L "$analysis_helper" "$helper_binary"
    # Fail unless the program contains code for this Mac's CPU (uname -m).
    /usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$helper_binary"
    # Only libraries supplied by macOS may be needed (awk exits 1 for any other).
    if ! /usr/bin/otool -L "$helper_binary" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }'; then
        # Explain the refusal.
        print -u2 "meedya-analysis-block depends on libraries outside macOS and cannot be bundled as-is."
        # Abort.
        exit 1
    fi
    # Sign the copy like the other bundled tools (hardened runtime for a real certificate), replacing any signature it had.
    "${sign[@]}" --force "$helper_binary"
    # The helper holds open-source Rust libraries, and licences such as MIT ask for their notice in every copy (D-409).
    # tools/make_helper_notices.zsh makes the folder of notices; MEEDYA_ANALYSIS_HELPER_NOTICES names it.
    helper_notices=${MEEDYA_ANALYSIS_HELPER_NOTICES:-}
    # A folder that holds the list of libraries is a real notices folder.
    if [[ -n "$helper_notices" && -f "$helper_notices/LIBRARIES.txt" ]]; then
        # Create the notices folder inside the app.
        mkdir -p "$bundle/Contents/Resources/Analysis Helper Notices"
        # Copy everything in it (the list and one folder per library).
        cp -R "$helper_notices/." "$bundle/Contents/Resources/Analysis Helper Notices/"
    # A release must not bundle the helper without its notices.
    elif [[ "$release_build" == true ]]; then
        # Explain the refusal.
        print -u2 "A release build cannot bundle meedya-analysis-block without the licence notices of its libraries (a missing notice would break their licences). Run tools/make_helper_notices.zsh <MeedyaSuite-core clone> <empty folder> and set MEEDYA_ANALYSIS_HELPER_NOTICES to that folder."
        # Abort.
        exit 1
    # A local build only warns.
    else
        # Say plainly what is missing.
        print -u2 "Warning: no MEEDYA_ANALYSIS_HELPER_NOTICES, so this local build has the helper without its library notices. A release build refuses this."
    fi
else
    # Say plainly that this build has no helper.
    print 'No MEEDYA_ANALYSIS_HELPER_BUILD set: this build has no analysis-summary helper, so the summary in the .meedyameta file is off.'
fi
# Prefer the explicit staging payload, then reuse the packaged MediaInfo binary and notice.
# Folder given by MEEDYA_MEDIAINFO_BUILD, or empty.
mediainfo_stage=${MEEDYA_MEDIAINFO_BUILD:-}
# Use the explicit folder when given.
if [[ -n "$mediainfo_stage" ]]; then
    # Program in that folder.
    mediainfo_binary="$mediainfo_stage/mediainfo"
    # Its licence page.
    mediainfo_notice="$mediainfo_stage/License.html"
# Otherwise reuse the copy inside the previous local build.
else
    # Program inside the earlier app.
    mediainfo_binary="$default_destination/Contents/MacOS/mediainfo"
    # Licence inside the earlier app.
    mediainfo_notice="$default_destination/Contents/Resources/MediaInfo Notices/License.html"
fi
# Both the executable and a non-empty licence must exist.
if [[ ! -x "$mediainfo_binary" || ! -s "$mediainfo_notice" ]]; then
    # Explain the refusal.
    print -u2 "Prepare the official MediaInfo CLI and licence and set MEEDYA_MEDIAINFO_BUILD. See README.md."
    # Abort.
    exit 1
fi
# Destination inside the app.
mediainfo_target="$bundle/Contents/MacOS/mediainfo"
# Copy the program.
cp -L "$mediainfo_binary" "$mediainfo_target"
# Fail unless it supports this CPU.
/usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$mediainfo_target"
# Capture the list of libraries it loads.
mediainfo_links=$(/usr/bin/otool -L "$mediainfo_target")
# Library lines start with whitespace; fail if any is outside /usr/lib or /System/Library. <<< feeds the captured text to awk.
if ! /usr/bin/awk '/^[[:space:]]/ && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }' <<< "$mediainfo_links"; then
    # Explain the refusal.
    print -u2 "MediaInfo must use only macOS libraries. Use the standalone MediaArea CLI."
    # Abort.
    exit 1
fi
# Create the notices folder.
mkdir -p "$bundle/Contents/Resources/MediaInfo Notices"
# Copy the licence into it.
cp "$mediainfo_notice" "$bundle/Contents/Resources/MediaInfo Notices/License.html"
# Sign the copied program.
"${sign[@]}" --force "$mediainfo_target"
# Smoke test and version print.
"$mediainfo_target" --version
# Bundle the pinned MKVToolNix programs (D-059). The payload is the official macOS build of MKVToolNix, whose
# command-line programs sit beside a libs folder holding Qt Core. MEEDYA_MKVTOOLNIX_BUILD names that folder
# (the Contents/MacOS folder of the official MKVToolNix app); without it the installed official app is read.
# Nothing in the payload is changed, moved or deleted: files are only read and copied.
# Folder with the pinned MKVToolNix facts: VERSION, TEAM_ID, SHA256SUMS, NOTICE.txt, COPYING.
mkv_notes="$sources/../third_party/mkvtoolnix"
# Folder holding the official MKVToolNix programs (MEEDYA_MKVTOOLNIX_BUILD, or the installed app).
mkv_stage=${MEEDYA_MKVTOOLNIX_BUILD:-/Applications/MKVToolNix.app/Contents/MacOS}
# Read the pinned version number from the VERSION file (zsh: $(<file) reads a file without running cat).
mkv_pin=$(<"$mkv_notes/VERSION")
# Where the programs go inside the app.
mkv_target="$bundle/Contents/MacOS/mkvtoolnix"
# Create the program folder, its libs folder and the notices folder.
mkdir -p "$mkv_target/libs" "$bundle/Contents/Resources/MKVToolNix Notices"
# Check that each program exists and is executable.
for mkv_file in mkvmerge mkvpropedit mkvextract; do
    # Missing program.
    if [[ ! -x "$mkv_stage/$mkv_file" ]]; then
        # Explain how to fix it.
        print -u2 "MKVToolNix $mkv_pin is needed: $mkv_stage/$mkv_file was not found. Install the official MKVToolNix app or set MEEDYA_MKVTOOLNIX_BUILD. See README.md."
        # Abort.
        exit 1
    fi
done
# Find the Qt Core library by name (the version digits vary); ls prints matches, head keeps the first.
mkv_core=$(/bin/ls "$mkv_stage"/libs/libQt6Core.6.*.*.dylib 2>/dev/null | /usr/bin/head -n 1)
# Nothing found, or not a regular file.
if [[ -z "$mkv_core" || ! -f "$mkv_core" ]]; then
    # Explain the refusal.
    print -u2 "MKVToolNix needs libs/libQt6Core in $mkv_stage."
    # Abort.
    exit 1
fi
# The programs must be the ones the project signed, and must match the pinned checksums, before they are re-signed.
# They must also be signed by the MKVToolNix project's own Developer ID (its team identifier is recorded in
# third_party/mkvtoolnix/TEAM_ID and NOTICE.txt), so a copy signed by anyone else stops the build (#183, D-106).
# Read the MKVToolNix project's Apple team identifier.
mkv_team=$(<"$mkv_notes/TEAM_ID")
# Code-signing requirement text: signed by Apple's chain with a leaf certificate whose organisational unit is that team.
mkv_requirement="anchor apple generic and certificate leaf[subject.OU] = \"$mkv_team\""
# Verify each program's signature, its origin and its CPU support.
for mkv_file in mkvmerge mkvpropedit mkvextract; do
    # Check the signature is intact (set -e stops on failure).
    /usr/bin/codesign --verify --strict "$mkv_stage/$mkv_file"
    # Check it satisfies the team requirement (signed by the real MKVToolNix project).
    if ! /usr/bin/codesign --verify --strict -R="$mkv_requirement" "$mkv_stage/$mkv_file"; then
        # Explain the refusal.
        print -u2 "$mkv_file was not signed by the MKVToolNix project (team $mkv_team). Use the official $mkv_pin download."
        # Abort (#183, D-106).
        exit 1
    fi
    # Fail unless it supports this CPU.
    /usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$mkv_stage/$mkv_file"
done
# Qt Core version for the release record (run plan section 7 step 4). First from the file name: libQt6Core.6.X.Y.dylib gives 6.X.Y.
# ${mkv_core:t} is the file name; the sed keeps only the digits between "libQt6Core." and ".dylib".
qt_version=$(print -r -- "${mkv_core:t}" | /usr/bin/sed -n 's/^libQt6Core\.\([0-9][0-9.]*\)\.dylib$/\1/p')
# Cross-check by reading the library's own "current version" from its load commands. otool -L only reads; no bundled program is run.
qt_inner=$(/usr/bin/otool -L "$mkv_core" 2>/dev/null | /usr/bin/sed -n '2s/.*current version \([0-9][0-9.]*\)).*/\1/p')
# The line the record carries; an unreadable name shows as "unknown" rather than stopping the build.
qt_line="Qt Core (bundled with MKVToolNix): ${qt_version:-unknown}"
# If the library's own number is readable and differs from the file name, say so in the record too.
if [[ -n "$qt_inner" && "$qt_inner" != "$qt_version" ]]; then
    # Both numbers, so a reader can see the disagreement.
    qt_line="$qt_line (file name) / $qt_inner (library's own current version)"
fi
# Same signature check for the Qt Core library.
/usr/bin/codesign --verify --strict "$mkv_core"
# Same origin check for the library.
if ! /usr/bin/codesign --verify --strict -R="$mkv_requirement" "$mkv_core"; then
    # Explain the refusal.
    print -u2 "Qt Core was not signed by the MKVToolNix project (team $mkv_team). Use the official $mkv_pin download."
    # Abort.
    exit 1
fi
# The pinned checksums, reformatted as 'hash  name' (two spaces, as shasum prints).
mkv_sums=$(/usr/bin/awk '{ print $1 "  " $2 }' "$mkv_notes/SHA256SUMS")
# The actual SHA-256 checksums of the staged files, in the same format; the subshell cd keeps the paths relative.
mkv_seen=$( ( cd "$mkv_stage" && /usr/bin/shasum -a 256 mkvmerge mkvpropedit mkvextract "libs/${mkv_core:t}" ) | /usr/bin/awk '{ print $1 "  " $2 }' )
# Any difference means the files are not the pinned release.
if [[ "$mkv_seen" != "$mkv_sums" ]]; then
    # Explain the refusal.
    print -u2 "The MKVToolNix files do not match third_party/mkvtoolnix/SHA256SUMS. Use the official $mkv_pin download."
    # Abort.
    exit 1
fi
# Only now is a staged program run, after its signature and checksum were checked (#183).
# Run mkvmerge (now trusted) and take the version number from its first line, removing a leading 'v'.
mkv_version=$("$mkv_stage/mkvmerge" --version | /usr/bin/awk '{ sub(/^v/, "", $2); print $2; exit }')
# Version must equal the pin.
if [[ "$mkv_version" != "$mkv_pin" ]]; then
    # Explain how to update the pin.
    print -u2 "MKVToolNix $mkv_version was found but $mkv_pin is pinned (third_party/mkvtoolnix/VERSION). Update the pin, SHA256SUMS and NOTICE.txt together."
    # Abort.
    exit 1
fi
# Only macOS libraries and the Qt Core library that is copied beside the programs may be used.
# Check the libraries each program and the Qt library load.
for mkv_file in "$mkv_stage/mkvmerge" "$mkv_stage/mkvpropedit" "$mkv_stage/mkvextract" "$mkv_core"; do
    # awk exits 1 for any library that is neither macOS-supplied nor the Qt Core copy.
    if ! /usr/bin/otool -L "$mkv_file" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// && $1 !~ /^@executable_path\/libs\/libQt6Core/ && $1 !~ /^@rpath\/libQt6Core/ { exit 1 }'; then
        # Explain the refusal.
        print -u2 "${mkv_file:t} depends on libraries that are not part of macOS or Qt Core."
        # Abort.
        exit 1
    fi
done
# The programs must not import Qt's JSON, CBOR or XML reader code, which is where the Qt faults fixed after the
# bundled Qt Core were (D-118). The check reads symbol names only and runs nothing.
# Run the repository's symbol check (python -I ignores the environment and current folder) on the three programs.
if ! /usr/bin/python3 -I "$sources/../tools/audit-checks/check_mkvtoolnix_qt_imports.py" "$mkv_stage/mkvmerge" "$mkv_stage/mkvpropedit" "$mkv_stage/mkvextract"; then
    # Explain the refusal.
    print -u2 "A MKVToolNix program imports Qt JSON, CBOR or XML reader code (D-118). Use an official release that does not."
    # Abort.
    exit 1
fi
# Copy the three programs into the app.
for mkv_file in mkvmerge mkvpropedit mkvextract; do
    # Copy one program.
    cp -L "$mkv_stage/$mkv_file" "$mkv_target/$mkv_file"
done
# The programs look for @executable_path/libs/libQt6Core.6.dylib, so the library takes that name.
# Copy the library under the fixed name the programs ask for.
cp -L "$mkv_core" "$mkv_target/libs/libQt6Core.6.dylib"
# Sign the library and the three programs (brace expansion mkv{merge,propedit,extract}).
for mkv_file in "$mkv_target/libs/libQt6Core.6.dylib" "$mkv_target"/mkv{merge,propedit,extract}; do
    # Sign one file.
    "${sign[@]}" --force "$mkv_file"
done
# Smoke test of the signed program.
"$mkv_target/mkvmerge" --version
# Ship the licence and notice.
cp "$mkv_notes/COPYING" "$mkv_notes/NOTICE.txt" "$bundle/Contents/Resources/MKVToolNix Notices/"
# The IAMF reference decoder (libiamf, built without AAC), a separate program the app runs to check each Eclipsa Audio file it makes (D-309, D-312).
# Its licence and patent notices, version and sources live in third_party/libiamf; the program itself is built by tools/build-iamfdec.zsh and never committed.
iamf_notes="$sources/../third_party/libiamf"
# Folder given by MEEDYA_IAMFDEC_BUILD (the output of tools/build-iamfdec.zsh), or empty.
iamf_stage=${MEEDYA_IAMFDEC_BUILD:-}
# Use the explicit folder when given.
if [[ -n "$iamf_stage" ]]; then
    # Program in that folder.
    iamf_binary="$iamf_stage/iamfdec"
    # Its build record, written by the build script next to it.
    iamf_record="$iamf_stage/BUILDINFO"
# Otherwise reuse the copy inside the previous local build (the MediaInfo pattern; nothing is downloaded).
else
    # Program inside the earlier app.
    iamf_binary="$default_destination/Contents/MacOS/iamfdec"
    # The record that build kept beside it.
    iamf_record="$default_destination/Contents/Resources/iamfdec-BUILDINFO"
fi
# The program must exist.
if [[ ! -x "$iamf_binary" ]]; then
    # Explain the refusal.
    print -u2 "Build the IAMF decoder with tools/build-iamfdec.zsh and set MEEDYA_IAMFDEC_BUILD. See README.md."
    # Abort.
    exit 1
fi
# The build record must be there, and must say this program was built with our own convex_hull_mw.c (D-312) and is this very file.
if [[ ! -f "$iamf_record" ]]; then
    # Explain the refusal.
    print -u2 "The IAMF decoder has no BUILDINFO record beside it; rebuild it with tools/build-iamfdec.zsh. See README.md."
    # Abort.
    exit 1
fi
# The SHA-256 of our replacement routine as it is in this source tree, and of the program being shipped.
iamf_hull_sha=$(/usr/bin/shasum -a 256 "$iamf_notes/convex_hull_mw.c" | /usr/bin/awk '{print $1}')
iamf_binary_sha=$(/usr/bin/shasum -a 256 "$iamf_binary" | /usr/bin/awk '{print $1}')
# The routine's hash must be recorded in BUILDINFO. The program's own hash is checked when it comes straight from the build
# folder; the copy inside an earlier app was signed afterwards, so its bytes legitimately differ from the record.
if ! /usr/bin/grep -q "^convex_hull_mw.c sha256: $iamf_hull_sha\$" "$iamf_record" \
    || { [[ -n "$iamf_stage" ]] && ! /usr/bin/grep -q "^iamfdec sha256: $iamf_binary_sha\$" "$iamf_record"; }; then
    # Explain the refusal.
    print -u2 "The IAMF decoder does not match its BUILDINFO or was not built with this source tree's convex_hull_mw.c; rebuild it with tools/build-iamfdec.zsh."
    # Abort.
    exit 1
fi
# Destination inside the app.
iamf_target="$bundle/Contents/MacOS/iamfdec"
# Copy the real file (-L follows links).
cp -L "$iamf_binary" "$iamf_target"
# Keep the build record in the app, so the next build that reuses this copy can check it too.
cp "$iamf_record" "$bundle/Contents/Resources/iamfdec-BUILDINFO"
# Fail unless it supports this CPU.
/usr/bin/lipo -verify_arch "$(/usr/bin/uname -m)" "$iamf_target"
# Library lines come after the file name; fail if any is outside /usr/lib or /System/Library, because only macOS-supplied libraries can be relied on.
if ! /usr/bin/otool -L "$iamf_target" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }'; then
    # Explain the refusal.
    print -u2 "iamfdec depends on libraries outside macOS and cannot be bundled as-is."
    # Abort.
    exit 1
fi
# The program's minimum macOS version (from its LC_BUILD_VERSION command); it must be 13.0 or lower, like the app, or it will not start on older Macs.
iamf_minos=$(/usr/bin/otool -l "$iamf_target" | /usr/bin/awk '/LC_BUILD_VERSION/ { f = 1 } f && $1 == "minos" { print $2; exit }')
# sort -V orders version numbers; the highest of the two must be 13.0.
if [[ -z "$iamf_minos" || "$(printf '%s\n13.0\n' "$iamf_minos" | /usr/bin/sort -V | /usr/bin/tail -1)" != "13.0" ]]; then
    # Explain the refusal.
    print -u2 "iamfdec must support macOS 13.0 or older; it says '${iamf_minos:-unknown}'. Rebuild it with tools/build-iamfdec.zsh."
    # Abort.
    exit 1
fi
# The symbol list of the program, to prove it has no AAC code but does have Opus and FLAC decoding.
iamf_symbols=$(/usr/bin/nm -a "$iamf_target")
# AAC code must be absent (D-309: AAC IAMF output is not offered while the check cannot decode it).
if /usr/bin/grep -Eq 'aacDecoder_|iamf_aac|aac_multistream' <<< "$iamf_symbols"; then
    # Explain the refusal.
    print -u2 "iamfdec contains AAC code; it must be built without it (tools/build-iamfdec.zsh)."
    # Abort.
    exit 1
fi
# Opus and FLAC decoding must be present, or the checker would only understand uncompressed sound.
if ! /usr/bin/grep -q 'opus_multistream' <<< "$iamf_symbols" || ! /usr/bin/grep -q 'FLAC__stream_decoder_new' <<< "$iamf_symbols"; then
    # Explain the refusal.
    print -u2 "iamfdec lacks Opus or FLAC decoding; rebuild it with tools/build-iamfdec.zsh."
    # Abort.
    exit 1
fi
# Sign the copy, replacing any signature it had (--force), so it carries the hardened runtime (and the timestamp in release builds).
"${sign[@]}" --force "$iamf_target"
# Smoke test of the signed program on a tiny committed IAMF file, run in a scratch folder because it writes a WAV file into its working folder.
iamf_scratch=$(/usr/bin/mktemp -d)
# Its report must list Opus and fLaC and must not list mp4a (AAC).
iamf_report=$(cd "$iamf_scratch" && "$iamf_target" -i1 -o1 "$iamf_notes/smoke.mp4" 2>&1 || true)
# Remove the scratch folder (a path just made by mktemp).
rm -rf "$iamf_scratch"
# Check the codec line.
if ! /usr/bin/grep -q 'codec capability:' <<< "$iamf_report" || ! /usr/bin/grep 'codec capability:' <<< "$iamf_report" | /usr/bin/grep -q 'Opus' ||
   ! /usr/bin/grep 'codec capability:' <<< "$iamf_report" | /usr/bin/grep -q 'fLaC' || /usr/bin/grep -q 'mp4a' <<< "$iamf_report"; then
    # Explain the refusal.
    print -u2 "iamfdec's codec report must show Opus and fLaC and no mp4a."
    # Abort.
    exit 1
fi
# Ship the notices and licences.
mkdir -p "$bundle/Contents/Resources/IAMF Decoder Notices"
# Everything in the notices folder except the test file and the replacement routine's source.
for iamf_file in "$iamf_notes"/*(.N); do
    # Skip the smoke file and the C source; they are build inputs, not notices.
    [[ "${iamf_file:t}" == (smoke.mp4|convex_hull_mw.c) ]] && continue
    # Copy one notice.
    cp "$iamf_file" "$bundle/Contents/Resources/IAMF Decoder Notices/"
done
# The line that goes into the release notes: the version and the hash of the signed program.
iamf_line="IAMF reference decoder: libiamf $(<"$iamf_notes/VERSION") (no AAC), sha256 $(/usr/bin/shasum -a 256 "$iamf_target" | /usr/bin/awk '{ print $1 }')"
# The app's own LGPL FFmpeg and FFprobe, with their notices (D-432, #590). MEEDYA_FFMPEG_LGPL_BUILD names the ROOT of the
# unpacked public FFmpeg archive: bin/ffmpeg-lgpl, bin/ffprobe-lgpl and 'FFmpeg Notices/' (with SOURCE-OFFER.txt) beside bin/.
# Not set: the build still works, carries no FFmpeg of its own, and says so.
ffmpeg_lgpl_build=${MEEDYA_FFMPEG_LGPL_BUILD:-}
# Whether the two programs were bundled, so they are signed below.
ffmpeg_lgpl_bundled=false
if [[ -z "$ffmpeg_lgpl_build" ]]; then
    print "NOTE: MEEDYA_FFMPEG_LGPL_BUILD is not set, so this app carries no FFmpeg of its own and uses the installed one."
else
    # Refuses FDK AAC code, --enable-gpl, --enable-nonfree and --enable-version3 builds, and a missing source offer.
    /bin/zsh "$repo/tools/check_ffmpeg_lgpl.zsh" "$ffmpeg_lgpl_build" || exit 1
    for ffmpeg_lgpl_name in ffmpeg-lgpl ffprobe-lgpl; do
        cp -L "$ffmpeg_lgpl_build/bin/$ffmpeg_lgpl_name" "$bundle/Contents/MacOS/$ffmpeg_lgpl_name"
        /bin/chmod 755 "$bundle/Contents/MacOS/$ffmpeg_lgpl_name"
    done
    /bin/mkdir -p "$bundle/Contents/Resources"
    cp -R "$ffmpeg_lgpl_build/FFmpeg Notices" "$bundle/Contents/Resources/"
    ffmpeg_lgpl_bundled=true
    print "Bundled the app's own LGPL FFmpeg and FFprobe from $ffmpeg_lgpl_build."
fi
# Keep the FDK-enabled binary and its licences in the local build only.
# Local builds only. fdk_build is the folder given by MEEDYA_FDK_BUILD, or empty.
if [[ "$release_build" == false ]]; then
    fdk_build=${MEEDYA_FDK_BUILD:-}
    # Explicit folder given.
    if [[ -n "$fdk_build" ]]; then
        # FFmpeg built with the FDK AAC encoder.
        fdk_binary="$fdk_build/ffmpeg-fdk"
        # The full Plus build (tools/build-plus-ffmpeg.zsh) keeps its programs in bin/; its licences stay beside bin/.
        if [[ ! -x "$fdk_binary" && -x "$fdk_build/bin/ffmpeg-fdk" ]]; then fdk_binary="$fdk_build/bin/ffmpeg-fdk"; fi
        # Its licences.
        fdk_licenses="$fdk_build/FDK Licenses"
    # The full private Plus FFmpeg pair (every component, licence-restricted ones too; tools/build-plus-ffmpeg.zsh, D-499) when it has been built.
    # Only the Plus copy and local builds reach this; the standard app never gets it (D-436, D-117).
    elif [[ -x "$repo/build/tool-builds/plus-ffmpeg-full/bin/ffmpeg-fdk" && -x "$repo/build/tool-builds/plus-ffmpeg-full/bin/ffprobe-fdk" && -d "$repo/build/tool-builds/plus-ffmpeg-full/FDK Licenses" ]]; then
        fdk_binary="$repo/build/tool-builds/plus-ffmpeg-full/bin/ffmpeg-fdk"
        fdk_licenses="$repo/build/tool-builds/plus-ffmpeg-full/FDK Licenses"
    # The copy of the FDK build kept for this purpose.
    elif [[ -x "$repo/build/tool-builds/fdk/ffmpeg-fdk" ]]; then
        fdk_binary="$repo/build/tool-builds/fdk/ffmpeg-fdk"
        fdk_licenses="$repo/build/tool-builds/fdk/FDK Licenses"
    # Reuse the earlier local build.
    else
        # Current default app.
        fdk_app="$default_destination"
        # Not there: try the older app name.
        if [[ ! -x "$fdk_app/Contents/MacOS/ffmpeg-fdk" ]]; then
            # Older app name.
            fdk_app="$repo/build/Meedya Remux Helper.app"
        fi
        # Program in the chosen app.
        fdk_binary="$fdk_app/Contents/MacOS/ffmpeg-fdk"
        # Its licences.
        fdk_licenses="$fdk_app/Contents/Resources/FDK Licenses"
    fi
    # Both must exist.
    if [[ ! -x "$fdk_binary" || ! -d "$fdk_licenses" ]]; then
        # Explain the refusal.
        print -u2 'Build the FDK encoder first and set MEEDYA_FDK_BUILD. See README.md.'
        # Abort.
        exit 1
    fi
    # Ask the program about the libfdk_aac encoder.
    encoder_help=$("$fdk_binary" -hide_banner -h encoder=libfdk_aac)
    # Glob test: the help text must name the encoder.
    if [[ "$encoder_help" != *'Encoder libfdk_aac ['* ]]; then
        # Explain the refusal.
        print -u2 'The supplied FFmpeg executable does not support libfdk_aac.'
        # Abort.
        exit 1
    fi
    # Copy the program into the app.
    cp "$fdk_binary" "$bundle/Contents/MacOS/ffmpeg-fdk"
    # Its ffprobe-fdk, when one sits beside it, makes the private FFmpeg a PAIR (D-436); the app uses the pair only when both are there.
    # fdk_probe_bundled stays false when there is none, so the build still works and the signing step below skips it.
    fdk_probe_bundled=false
    if [[ -x "${fdk_binary:h}/ffprobe-fdk" ]]; then
        # Copy it into the app beside ffmpeg-fdk.
        cp "${fdk_binary:h}/ffprobe-fdk" "$bundle/Contents/MacOS/ffprobe-fdk"
        fdk_probe_bundled=true
    else
        print "NOTE: no ffprobe-fdk beside $fdk_binary, so the Plus app carries a lone ffmpeg-fdk and uses its public FFmpeg pair."
    fi
    # Copy the licence folder.
    cp -R "$fdk_licenses" "$bundle/Contents/Resources/"
    # D-508: the Plus copy ALWAYS carries libdvdcss (linked into ffmpeg-fdk, with its licence file in the licence folder). An FFmpeg without it is refused.
    if ! /usr/bin/grep -qa -e 'dvdcss_open' "$fdk_binary" || [[ ! -f "$bundle/Contents/Resources/FDK Licenses/libdvdcss-COPYING-GPLv2.txt" ]]; then
        # Explain the refusal.
        print -u2 'The private FFmpeg has no libdvdcss (D-508). Rebuild it with tools/build-plus-ffmpeg.zsh.'
        # Abort.
        exit 1
    fi
fi
# Copy the worker and its helper scripts into the app’s resource directory.
# Brace expansion: copy every listed worker, data and helper file into the app's resources. A file missing from this list is missing from the built app, so a new module must be added here.
cp "$engine_src"/{remux_helper.py,disc_common.py,disc_bluray.py,disc_dvd.py,disc_save.py,disc_custom_path.py,two_view_copy.py,audio_flags.py,audio_reencode.py,downmix.py,flac_streaminfo.py,mp4_audio_boxes.py,dts_variant.py,stereo_kind.py,meedyameta_fields.py,iamf_create.py,truehd_versions.py,pgs_sets.py,remux_trim.py,trim_attachments.py,caption_tracks.py,catalog_lookup.py,eidr.py,music_catalog.py,embedded_captions.py,flac_removal.py,library_metadata.py,subtitle_files.py,video_preservation.py,hdr_metadata.py,shipped_helpers.py,hdr_measure.py,trickplay.py,media_analysis.py,job_control.py,file_claims.py,leftovers.py,audio_export.py,plain_copy.py,properties_model.py,properties_read.py,properties_ours.py,inventory.py,job_progress.py,check_steps.py,packet_memory.py,quick_check.py,join_space.py,free_space.py,make_room.py,output_names.py,loss_items.py,recording_details.py,ffmpeg_choice.py,exact_starts.py,exact_sections.py,mp4_edits.py,web_optimised.py,layout_repair.py,chapters.py,ordered_editions.py,edition_filter.py,chapter_files.py,chapter_signals.py,letterbox.py,display_section.py,display_signals.py,display_write.py,afd.py,dv_level5.py,chapter_summary.py,chapter_suggest.py,chapter_save.py,chapter_sound.py,chapter_mp4.py,chapter_pictures.py,meedyameta.py,meedyameta_write.py,meedyameta_sidecar.py,meedyameta.schema.json,image_rules.py,svg_clean.py,lead_in_checks.py,lossless.py,matroska_details.py,matroska_keep.py,auro_detect.py,picture_shapes.py,ts_segments.py,safe_xml.py,damaged_input.py,input_format.py,broadcast_guide.py,compact_flac.c,pgs_images.c,pgs_states.c,singalong.py,singalong_step.py,ocr_corrections.py,ocr_corrections.json,language-names.txt,language_tags.py,language-subtag-registry.txt,iso-639-2.txt} \
    "$bundle/Contents/Resources/"
# The brightness measuring for measured HDR10+ and Dolby Vision 8.1 (H5, H6): the Python rules and the C program the worker compiles when it first needs it (like pgs_states.c).
cp "$engine_src"/{hdr_measure.py,hdr_measure.c} "$bundle/Contents/Resources/"
# pgs_ocr.swift is Apple-only source (it uses Vision) but the worker compiles it from beside itself, so it is copied flat into the same folder.
cp "$apple_src/pgs_ocr.swift" "$bundle/Contents/Resources/"
# The self-contained subtitle writer package (D-449): copied as a folder beside the worker, without its tests or caches.
rm -rf "$bundle/Contents/Resources/subtitle_writer"
cp -R "$engine_src/subtitle_writer" "$bundle/Contents/Resources/subtitle_writer"
rm -rf "$bundle/Contents/Resources/subtitle_writer/tests" "$bundle/Contents/Resources/subtitle_writer/__pycache__"
# Credit and licences for the Auro-3D detection code that auro_detect.py was rewritten from.
# Create the notices folder.
mkdir -p "$bundle/Contents/Resources/Auro-3D Detection Notices"
# Copy the notice.
cp "$sources/../third_party/auro3d/NOTICE.txt" "$bundle/Contents/Resources/Auro-3D Detection Notices/"
# Credit and licences for the open-licence fonts whose music-note glyphs became the templates in pgs_ocr.swift (D-300 step 4).
# Create the notices folder.
mkdir -p "$bundle/Contents/Resources/OCR Note Glyph Notices"
# Copy the notice and the three licence texts.
cp "$sources/../third_party/ocr-note-glyphs/"* "$bundle/Contents/Resources/OCR Note Glyph Notices/"
# The language list is the IANA Language Subtag Registry (CC0); its notice goes with it (D-409).
# Create the notices folder.
mkdir -p "$bundle/Contents/Resources/Language Registry Notices"
# Copy the notice.
cp "$sources/../third_party/iana-language-registry/NOTICE.txt" "$bundle/Contents/Resources/Language Registry Notices/"
# The text the standard About window shows by itself (D-409).
cp "$apple_src/Credits.html" "$bundle/Contents/Resources/Credits.html"
# The in-app guide is the repository's user guide.
# Copy the guide.
cp "$sources/../docs/USER_GUIDE.md" "$bundle/Contents/Resources/"
# The icon needs rsvg-convert (from librsvg) to render the SVG.
if ! command -v rsvg-convert >/dev/null; then
    # Explain how to install it.
    print -u2 "Install the icon build dependency with: brew install librsvg"
    # Abort.
    exit 1
fi
# The icon's source picture.
icon_source="$apple_src/MeedyaMuxer.svg"
# Build the .icns icon file from the SVG.
/usr/bin/python3 "$apple_src/build_app_icon.py" "$icon_source" "$bundle/Contents/Resources/MeedyaMuxer.icns"
# Also ship the SVG itself.
cp "$icon_source" "$bundle/Contents/Resources/"
# Render the TMDB logo to a 192 pixel wide PNG for the About/credits screen.
rsvg-convert -w 192 "$apple_src/TMDB-Approved.svg" -o "$bundle/Contents/Resources/TMDB-Approved.png"
# Use a UTC timestamp so the app title and logs identify the exact build.
# UTC date and time, written into Info.plist as MacRemuxBuildID. NOTE: this is a timestamp, separate from CFBundleVersion (the build number); A18 says the shown number must be the build number, not a timestamp.
build_id=$(/bin/date -u +%Y%m%d-%H%M%S)
# The build number and version, typed by hand for each release (A18: the number only counts up). The Live Activity add-on uses the same two values.
app_build=122
app_version=0.38.0
# The Live Activity gate (D-440, D-441, D-443): decided BEFORE the app is compiled, because the app's own Swift files only use ActivityKit
# when the SDK has it for the Mac (27.3 or newer). Older SDKs list ActivityKit but mark every type unavailable on macOS.
# The installed SDK's version, for example 27.3; empty when xcrun cannot say (then the add-on is simply left out).
live_sdk=$(/usr/bin/xcrun --show-sdk-version 2>/dev/null || true)
# True only when that SDK is 27.3 or newer; sort -V orders version numbers and the oldest comes first. A failed lookup counts as "not included".
live_activity_included=false
if [[ -n "$live_sdk" && "$(printf '%s\n27.3\n' "$live_sdk" | /usr/bin/sort -V | /usr/bin/head -n 1)" == 27.3 ]]; then
    live_activity_included=true
fi
# Extra compiler words for the app, and the app plist's Live Activity key: both stay empty unless the add-on is included.
live_app_flags=()
live_plist_key=""
if [[ "$live_activity_included" == true ]]; then
    # The flag turns the ActivityKit code on; ActivityKit is linked weakly so the app still starts on macOS 13.
    live_app_flags=(-D MEEDYA_LIVE_ACTIVITY -Xlinker -weak_framework -Xlinker ActivityKit)
    # The app says it supports Live Activities only when the add-on is in the bundle.
    live_plist_key="<key>NSSupportsLiveActivities</key><true/>"
fi
# Write Info.plist from a here-document. It is unquoted, so $build_id is expanded. (No comments can go inside it.) CFBundleVersion and CFBundleShortVersionString are typed by hand for each release.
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
    <key>CFBundleVersion</key><string>$app_build</string>
    <key>CFBundleShortVersionString</key><string>$app_version</string>
    <key>MacRemuxBuildID</key><string>$build_id</string>
    <key>MeedyaTakesCopySlot</key><true/>
    <key>CFBundleDocumentTypes</key>
    <array>
        <dict>
            <key>CFBundleTypeName</key><string>Media file</string>
            <key>CFBundleTypeRole</key><string>Viewer</string>
            <key>LSHandlerRank</key><string>Alternate</string>
            <key>CFBundleTypeExtensions</key>
            <array><string>mkv</string><string>mp4</string><string>m4v</string><string>mov</string><string>mk3d</string><string>webm</string><string>ogv</string><string>mpg</string><string>mpeg</string><string>vob</string><string>ts</string><string>m2ts</string><string>mts</string><string>avi</string><string>wmv</string><string>asf</string><string>flv</string><string>3gp</string><string>3g2</string><string>mxf</string><string>h264</string><string>264</string><string>avc</string><string>h265</string><string>265</string><string>hevc</string><string>m2v</string><string>m1v</string><string>m4a</string><string>m4b</string><string>qta</string><string>mka</string><string>weba</string><string>mp3</string><string>mp2</string><string>mpa</string><string>aac</string><string>ac3</string><string>eac3</string><string>ec3</string><string>ac4</string><string>dts</string><string>dtshd</string><string>thd</string><string>truehd</string><string>mlp</string><string>flac</string><string>wav</string><string>aif</string><string>aiff</string><string>caf</string><string>wma</string><string>ogg</string><string>oga</string><string>opus</string><string>vorbis</string><string>tta</string><string>w64</string><string>rf64</string><string>bwf</string><string>m2t</string><string>tp</string><string>trp</string><string>evo</string><string>evob</string><string>mod</string><string>tod</string><string>vro</string><string>wtv</string><string>f4v</string><string>divx</string><string>dv</string><string>nut</string><string>ivf</string><string>obu</string><string>av1</string></array>
        </dict>
        <dict>
            <key>CFBundleTypeName</key><string>Disc image</string>
            <key>CFBundleTypeRole</key><string>Viewer</string>
            <key>LSHandlerRank</key><string>Alternate</string>
            <key>CFBundleTypeExtensions</key>
            <array><string>iso</string></array>
        </dict>
    </array>
    <key>LSMinimumSystemVersion</key><string>13.0</string>
    $live_plist_key
    <key>NSHighResolutionCapable</key><true/>
    <key>NSAppleEventsUsageDescription</key><string>MeedyaMuxer asks System Events to put the Mac to sleep, restart it or shut it down when every queued job has finished, only if you chose that in Settings.</string>
</dict>
</plist>
PLIST
# Build the Swift UI and the separately invoked system Trash helper.
# Compile the Swift app, optimised (-O) for this CPU, with every listed source file into one program; -parse-as-library because there is no top-level code file.
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$apple_src/MacRemuxHelperApp.swift" "$apple_src/CatalogSettings.swift" "$apple_src/FFmpegSide.swift" "$apple_src/LanguageSuggestionField.swift" "$apple_src/CatalogChoices.swift" "$apple_src/CatalogQuestion.swift" "$apple_src/AppIdentity.swift" "$apple_src/InstanceSlots.swift" "$apple_src/FileClaims.swift" "$apple_src/TrimPlayer.swift" "$apple_src/HelpGuide.swift" "$apple_src/LossNotice.swift" "$apple_src/CompanionPlans.swift" "$apple_src/OptionApplicability.swift" "$apple_src/TrimUnitSwitch.swift" "$apple_src/StereoChoice.swift" "$apple_src/JoinAudioChoice.swift" "$apple_src/JoinSoundDrift.swift" "$apple_src/ChapterModel.swift" "$apple_src/ChapterPlayer.swift" "$apple_src/ChapterEditor.swift" "$apple_src/EditionFilterSheet.swift" "$apple_src/SuggestChaptersSheet.swift" "$apple_src/BlackBarsInVideoSheet.swift" "$apple_src/ChapterWorkerStream.swift" "$apple_src/ChapterPictures.swift" "$apple_src/ResizableSheet.swift" "$apple_src/SettingsStore.swift" "$apple_src/PaneSplit.swift" "$apple_src/InstallPlace.swift" "$apple_src/OutputName.swift" "$apple_src/OutputNameViews.swift" "$apple_src/ProgressEstimate.swift" "$apple_src/AnalysisProgress.swift" "$apple_src/QueueProgress.swift" "$apple_src/QueueJobs.swift" "$apple_src/QueueStore.swift" "$apple_src/TimeMachineDrive.swift" "$apple_src/MetadataMarks.swift" "$apple_src/ProgressViews.swift" "$apple_src/OutputPump.swift" "$apple_src/WorkerText.swift" "$apple_src/CompletionAction.swift" "$apple_src/PropertiesModel.swift" "$apple_src/PropertiesView.swift" "$apple_src/PropertiesReading.swift" "$apple_src/FormatBadge.swift" "$apple_src/PropertiesTextView.swift" "$apple_src/SettingsLayout.swift" "$apple_src/MainWindowLayout.swift" "$apple_src/AudioReencodeViews.swift" "$apple_src/LiveActivityState.swift" "$apple_src/LiveActivityAttributes.swift" "$apple_src/LiveActivityBridge.swift" "$apple_src/DiscModel.swift" "$apple_src/DiscEngine.swift" "$apple_src/DiscSheetModel.swift" "$apple_src/DiscSheet.swift" "$apple_src/DiscScenePicker.swift" "$apple_src/QueueOptions.swift" "$apple_src/QueueInspection.swift" "$apple_src/HDRToggles.swift" "$apple_src/OptionControls.swift" "$apple_src/FileOptionsEditor.swift" "$apple_src/InputFileRow.swift" "$apple_src/QueuePane.swift" "$apple_src/OptionResolver.swift" "$apple_src/OptionDefaults.swift" "$apple_src/OptionGroups.swift" "$apple_src/FileReadiness.swift" "$apple_src/OptionText.swift" "$apple_src/HDROptions.swift" "$apple_src/OptionColumns.swift" "$apple_src/DroppedFiles.swift" "$apple_src/InputRowParts.swift" "$apple_src/ListUndo.swift" "$apple_src/JoinChecking.swift" "$apple_src/ClipLengths.swift" "$apple_src/TrimText.swift" "$apple_src/JoinRefusal.swift" "$apple_src/JoinAlerts.swift" "$apple_src/JoinReview.swift" "$apple_src/JoinReviewBuilder.swift" "$apple_src/JoinReviewWindow.swift" "$apple_src/KeptPart.swift" "$apple_src/JoinClipRows.swift" "$apple_src/RunLogText.swift" "$apple_src/RunLogDock.swift" "$apple_src/JoinReviewLayout.swift" "$apple_src/EngineLines.swift" "$apple_src/EngineCall.swift" "$apple_src/CoverRules.swift" "$apple_src/CoverPicture.swift" "$apple_src/LookUpModel.swift" "$apple_src/LookUpSession.swift" "$apple_src/LookUpWindow.swift" "$apple_src/LayoutFix.swift" "$apple_src/LayoutFixSheet.swift" "${live_app_flags[@]}" -o "$bundle/Contents/MacOS/MeedyaMuxer"
# Compile TrashOriginal, the separate helper that moves a file to the Trash.
/usr/bin/xcrun swiftc -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$apple_src/TrashOriginal.swift" -o "$bundle/Contents/MacOS/TrashOriginal"
# Compile AppleAudioCopy, a helper that uses Apple's audio frameworks.
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$apple_src/AppleAudioCopy.swift" -o "$bundle/Contents/MacOS/AppleAudioCopy"
# Compile AppleDecodeCheck, a helper that checks whether Apple can decode a file.
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$apple_src/apple_decode_check.swift" -o "$bundle/Contents/MacOS/AppleDecodeCheck"
# The picture helper: reads one picture file in its own process, shrinking it while it decodes (D-131).
# Compile ImagePrepare (the picture helper described above).
/usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O \
    -target "$(/usr/bin/uname -m)-apple-macos13.0" \
    -module-cache-path "$scratch/cache" \
    "$apple_src/image_prepare.swift" -o "$bundle/Contents/MacOS/ImagePrepare"
# The helper programs the worker used to compile on the user's Mac (#712): built here, signed below, and found by the worker first
# (src/engine/shipped_helpers.py). The compile steps in the worker stay as the development fallback. Same CPU as the other helpers.
# hdr_measure: measures the brightness of each scene (plain C, maths library only).
/usr/bin/xcrun clang -O2 -target "$(/usr/bin/uname -m)-apple-macos13.0" "$engine_src/hdr_measure.c" -o "$bundle/Contents/MacOS/hdr_measure" -lm
# pgs_states: reads the pixel colours of a Blu-ray picture subtitle (plain C, maths library only).
/usr/bin/xcrun clang -O2 -target "$(/usr/bin/uname -m)-apple-macos13.0" "$engine_src/pgs_states.c" -o "$bundle/Contents/MacOS/pgs_states" -lm
# pgs_ocr: reads the text of a subtitle picture with Apple's Vision framework.
/usr/bin/xcrun swiftc -swift-version 5 -O -target "$(/usr/bin/uname -m)-apple-macos13.0" -module-cache-path "$scratch/cache" \
    "$apple_src/pgs_ocr.swift" -o "$bundle/Contents/MacOS/pgs_ocr"
# pgs_images: turns picture subtitles into PNG files. It uses FFmpeg's libraries and libpng, so it is shipped only when those can be
# linked in without leaving anything outside macOS itself (a static FFmpeg kit named by MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH, a pkg-config folder).
# Otherwise it is left out, said so plainly, and the worker compiles it where a compiler exists or refuses as before.
pgs_images_built=false
if [[ -n "${MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH:-}" ]]; then
    pgs_flag_text=$(PKG_CONFIG_PATH="$MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH" /usr/bin/env pkg-config --static --cflags --libs libavformat libavcodec libavutil libpng 2>/dev/null || true)
    if [[ -n "$pgs_flag_text" ]] \
        && /usr/bin/xcrun clang -O2 -target "$(/usr/bin/uname -m)-apple-macos13.0" "$engine_src/pgs_images.c" -o "$bundle/Contents/MacOS/pgs_images" ${=pgs_flag_text} 2>/dev/null \
        && /usr/bin/otool -L "$bundle/Contents/MacOS/pgs_images" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }'; then
        pgs_images_built=true
    else
        /bin/rm -f -- "$bundle/Contents/MacOS/pgs_images"
        print "NOTE: pgs_images was NOT built into the app (the FFmpeg kit could not be linked cleanly); the worker compiles it where a compiler exists."
    fi
else
    print "NOTE: MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH is not set, so pgs_images is not built into the app; the worker compiles it where a compiler exists."
fi
# Where the add-on goes inside the app.
live_appex="$bundle/Contents/PlugIns/MeedyaMuxerLiveActivity.appex"
if [[ "$live_activity_included" == true ]]; then
    # An extension is a small bundle: Contents/MacOS holds its program, Contents/Info.plist describes it.
    mkdir -p "$live_appex/Contents/MacOS"
    # Same version and build number as the app (A18). No App Group is used.
    cat > "$live_appex/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
    <key>CFBundleDevelopmentRegion</key><string>en</string>
    <key>CFBundleSupportedPlatforms</key><array><string>MacOSX</string></array>
    <key>CFBundleDisplayName</key><string>MeedyaMuxer Live Activity</string>
    <key>CFBundleName</key><string>MeedyaMuxerLiveActivity</string>
    <key>CFBundleIdentifier</key><string>com.MeedyaSuite.MeedyaMuxer.LiveActivity</string>
    <key>CFBundleExecutable</key><string>MeedyaMuxerLiveActivity</string>
    <key>CFBundlePackageType</key><string>XPC!</string>
    <key>CFBundleVersion</key><string>$app_build</string>
    <key>CFBundleShortVersionString</key><string>$app_version</string>
    <key>LSMinimumSystemVersion</key><string>27.3</string>
    <key>NSExtension</key>
    <dict>
        <key>NSExtensionPointIdentifier</key><string>com.apple.widgetkit-extension</string>
    </dict>
</dict>
</plist>
PLIST
    # Compile the add-on as an app extension (-application-extension); its entry point is the system's extension loader.
    /usr/bin/xcrun swiftc -parse-as-library -application-extension -swift-version 5 -O \
        -target "$(/usr/bin/uname -m)-apple-macos27.3" \
        -module-cache-path "$scratch/cache" \
        -D MEEDYA_LIVE_ACTIVITY -Xlinker -e -Xlinker _NSExtensionMain \
        "$apple_src/LiveActivityState.swift" "$apple_src/LiveActivityAttributes.swift" "$apple_src/LiveActivityWidget.swift" \
        -o "$live_appex/Contents/MacOS/MeedyaMuxerLiveActivity"
    # Sign the add-on first, sandboxed, with the same options as the other programs; the app is signed after it.
    "${sign[@]}" --force --entitlements "$apple_src/MeedyaMuxerLiveActivity.entitlements" "$live_appex"
else
    # Say so plainly, so nobody thinks the build has the feature.
    print "Live Activity not included: the installed SDK (${live_sdk:-unknown}) is older than 27.3."
fi
# Sign each helper. The main program is signed with the whole bundle below.
"${sign[@]}" --force "$bundle/Contents/MacOS/AppleDecodeCheck"
"${sign[@]}" --force "$bundle/Contents/MacOS/ImagePrepare"
# The helpers made above (#712), signed with the hardened runtime like the others.
for shipped_helper in hdr_measure pgs_states pgs_ocr pgs_images; do
    # pgs_images exists only when it could be built.
    if [[ -f "$bundle/Contents/MacOS/$shipped_helper" ]]; then
        "${sign[@]}" --force "$bundle/Contents/MacOS/$shipped_helper"
    fi
done
"${sign[@]}" --force "$bundle/Contents/MacOS/AppleAudioCopy"
# --force replaces the signature the compiler already put on the program, as for the other helpers, so it carries the hardened runtime (D-095).
"${sign[@]}" --force "$bundle/Contents/MacOS/TrashOriginal"
# The app's own LGPL FFmpeg and FFprobe, signed like the other bundled tools.
if [[ "$ffmpeg_lgpl_bundled" == true ]]; then
    "${sign[@]}" --force "$bundle/Contents/MacOS/ffmpeg-lgpl"
    "${sign[@]}" --force "$bundle/Contents/MacOS/ffprobe-lgpl"
fi
# Local builds only: sign the FDK program.
if [[ "$release_build" == false ]]; then
    # Sign it.
    "${sign[@]}" --force "$bundle/Contents/MacOS/ffmpeg-fdk"
    # The private ffprobe, when it was copied.
    if [[ "$fdk_probe_bundled" == true ]]; then
        "${sign[@]}" --force "$bundle/Contents/MacOS/ffprobe-fdk"
    fi
fi
# Sign the complete bundle after adding its helper executables and resources.
# Sign the whole app with its entitlements file (the permissions it asks for).
"${sign[@]}" --entitlements "$apple_src/MeedyaMuxer.entitlements" "$bundle"
# Verify the finished bundle, including everything inside it.
/usr/bin/codesign --verify --deep --strict "$bundle"
if [[ "$sign_identity" != - ]]; then
    # Only real certificates can carry the hardened runtime flag.
    # Every program and library, and the app itself, must carry the hardened runtime flag (D-095).
    # Count of checked files.
    hardened=0
    # Read each file name from the find output; -d '' means names end in a NUL byte, so unusual names are safe.
    while IFS= read -r -d '' item; do
        # Only programs and libraries (Mach-O files) need the flag.
        if /usr/bin/file -b "$item" | /usr/bin/grep -q 'Mach-O'; then
            # Show the signature details and look for 'runtime' in the flags.
            if ! /usr/bin/codesign -dv --verbose=4 "$item" 2>&1 | /usr/bin/grep -q '^CodeDirectory.*flags=.*(.*runtime'; then
                # Name the offending file relative to the app.
                print -u2 "${item#$bundle/} is not signed with the hardened runtime."
                # Abort.
                exit 1
            fi
            # Count it.
            hardened=$((hardened + 1))
        fi
    # Process substitution feeds the loop without a pipe, so hardened keeps its value after the loop.
    done < <(/usr/bin/find "$bundle" -type f -print0)
    # Same check for the app itself.
    if ! /usr/bin/codesign -dv --verbose=4 "$bundle" 2>&1 | /usr/bin/grep -q '^CodeDirectory.*flags=.*(.*runtime'; then
        # Explain the refusal.
        print -u2 "The app itself is not signed with the hardened runtime."
        # Abort.
        exit 1
    fi
    # Report the count.
    print "Hardened runtime confirmed on $hardened program(s) and library file(s), and on the app."
fi
# Notarise the signed release app and staple the ticket, when a notarytool profile is configured (D-095).
# File that will hold the notarisation result.
notary_record="$scratch/notarisation.txt"
# Release builds only.
if [[ "$release_build" == true ]]; then
    # Ad hoc signed: cannot be notarised.
    if [[ "$sign_identity" == - ]]; then
        # Say so plainly in the build output.
        print 'NOT NOTARISED: this build is signed ad hoc (no Developer ID certificate), which Apple cannot notarise.'
        # Record it too, so the archive notes carry it.
        print 'MeedyaMuxer: NOT NOTARISED (signed ad hoc)' > "$notary_record"
        # The Qt Core version goes into this record too.
        print -r -- "$qt_line" >> "$notary_record"
        # So does the IAMF decoder line.
        print -r -- "$iamf_line" >> "$notary_record"
    # A Developer ID signature exists.
    else
        # Submit to Apple, wait, staple the ticket, and write the result to the record file. --note adds the Qt Core line whatever the outcome.
        "$repo/tools/notarize_release.zsh" --bundle "$bundle" --record "$notary_record" --note "$qt_line" --note "$iamf_line"
    fi
fi
# Use the signed-bundle publication helper after verification succeeds.
# Copy the installer source to main.swift (a Swift program's entry file must have that name).
cp "$apple_src/InstallApp.swift" "$scratch/main.swift"
# Compile the installer together with AppIdentity.swift.
/usr/bin/xcrun swiftc -swift-version 5 -module-cache-path "$scratch/cache" \
    "$scratch/main.swift" "$apple_src/AppIdentity.swift" -o "$scratch/install-app"
# Run it: it puts the finished app at the destination safely (replace or new).
"$scratch/install-app" "$bundle" "$destination" "$install_mode"
# Release only: make the archive and DMG.
if [[ "$release_build" == true ]]; then
    # Name of the zip archive.
    archive="${destination:h}/MeedyaMuxer-macOS-$(/usr/bin/uname -m).zip"
    # ditto keeps macOS metadata: -c creates, -k makes a zip, --keepParent keeps the .app folder at the top.
    /usr/bin/ditto -c -k --keepParent "$destination" "$scratch/release.zip"
    # Move the zip into place only when complete.
    /bin/mv -f -- "$scratch/release.zip" "$archive"
    # The result of the notarisation (or the fact that there was none) is kept beside the archive.
    # Copy the notarisation record beside the archive.
    /bin/cp -f -- "$notary_record" "${archive:r}-notarisation.txt"
    # Show the first three lines of the record.
    /usr/bin/head -n 3 "$notary_record"
    # Print the archive path (-r: no escape handling; -- ends options). NOTE: A17 says a macOS release publishes only the DMG and its .sha256, yet a ZIP and a notarisation text file are still made here; whether they are published is decided elsewhere.
    print -r -- "$archive"
    # The DMG is what is published (D-135). It is made from the stapled app, notarised and stapled itself, and the app inside is
    # checked. An app that is not notarised (ad hoc, or no profile) gets no DMG.
    # Make the DMG only if Apple accepted the app.
    if /usr/bin/grep -q '^Notarisation status: Accepted' "$notary_record"; then
        # Build, sign, notarise, staple and check the DMG.
        "$repo/tools/make_dmg.zsh" "$destination" "${destination:h}" --record "${archive:r}-notarisation.txt" --release
    # Not notarised.
    else
        # Say why there is no DMG.
        print 'No DMG made: the app is not notarised, so there is nothing that could be published.'
    fi
# Local build.
else
    # Print the app path.
    print -r -- "$destination"
fi
# Every standard build also makes the private plus copy (D-333). A build to any other place does not.
if [[ "$destination" == "$default_destination" || "$destination" == "$release_destination" ]]; then
    print 'Making the private MeedyaMuxer Plus copy (never publish it)…'
    # A failure here leaves the build above as it is, and the earlier plus copy in place.
    if ! /bin/zsh "$repo/BuildApp.command" "$plus_destination"; then
        print -u2 'WARNING: the MeedyaMuxer Plus copy was NOT made. Any copy in build/release/MeedyaMuxerPlus/ is older than this build.'
    fi
fi
