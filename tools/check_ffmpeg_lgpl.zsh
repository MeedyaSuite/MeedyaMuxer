#!/bin/zsh
# Checks the unpacked public FFmpeg archive that BuildApp.command bundles into the standard app (D-432, #590).
# Usage: tools/check_ffmpeg_lgpl.zsh ARCHIVE_ROOT   (the folder holding bin/ffmpeg-lgpl, bin/ffprobe-lgpl and 'FFmpeg Notices/')
# Exit 0 when the archive may be bundled; otherwise a plain message on standard error and exit 1.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Stop on any error, unset variable or failed pipe, so a problem cannot be missed.
set -euo pipefail
# The archive folder given on the command line (empty if none).
root=${1:-}
# The folder this script lives in, used to find tool_pins.py.
here=${0:A:h}
# fail() prints its message on standard error and stops with exit 1.
fail() { print -u2 "$1"; exit 1; }
# The folder must be given and must exist.
[[ -n "$root" && -d "$root" ]] || fail "MEEDYA_FFMPEG_LGPL_BUILD must name the unpacked FFmpeg archive folder (the one holding bin/ and 'FFmpeg Notices/')."
# Check both programs in turn.
for name in ffmpeg-lgpl ffprobe-lgpl; do
    # Each program must exist and be runnable.
    [[ -x "$root/bin/$name" ]] || fail "The FFmpeg archive has no runnable bin/$name."
    # The programs are scanned strictly for FDK AAC code, as the tool fetcher does.
    /usr/bin/python3 -I "$here/tool_pins.py" scan public "$root/bin/$name" \
        || fail "$name contains FDK AAC code, which the standard app must never carry (D-117, D-403)."
    # libdvdcss (DVD decryption, D-508) is private to the Plus copy; its code (the function name dvdcss_open) must never be in the standard app.
    /usr/bin/grep -qa -e 'dvdcss_open' "$root/bin/$name" && fail "$name contains libdvdcss, which the standard app must never carry (D-508)."
    # The build options the program reports: refuse GPL, non-free and version-3 builds.
    # Ask the program for its version text, which lists how it was built.
    banner=$("$root/bin/$name" -hide_banner -version 2>&1) || fail "$name did not run."
    # These build options are not allowed in the standard app.
    for refused in --enable-gpl --enable-nonfree --enable-version3; do
        # Fail if the banner shows a refused option.
        [[ "$banner" != *"$refused"* ]] || fail "$name was built with $refused, which the standard app must never carry (D-403)."
    done
done
# The source offer must exist and not be empty.
[[ -s "$root/FFmpeg Notices/SOURCE-OFFER.txt" ]] || fail "The FFmpeg archive has no 'FFmpeg Notices/SOURCE-OFFER.txt'."
# The notices: upstream licence texts may mention FDK AAC; a notice that says FDK AAC is included in this build is refused.
# Scan the notices; the helper prints its own message when it refuses.
/usr/bin/python3 -I "$here/tool_pins.py" scan-notices "$root/FFmpeg Notices" || exit 1
# Everything passed, so say so.
print "FFmpeg archive at $root passed: no FDK AAC, no libdvdcss, no --enable-gpl/--enable-nonfree/--enable-version3, notices and source offer present."
