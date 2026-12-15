#!/bin/zsh
# Checks the unpacked public FFmpeg archive that BuildApp.command bundles into the standard app (D-432, #590).
# Usage: tools/check_ffmpeg_lgpl.zsh ARCHIVE_ROOT   (the folder holding bin/ffmpeg-lgpl, bin/ffprobe-lgpl and 'FFmpeg Notices/')
# Exit 0 when the archive may be bundled; otherwise a plain message on standard error and exit 1.
# Copyright © 2026 MWBM Partners. All rights reserved.
set -euo pipefail
root=${1:-}
here=${0:A:h}
fail() { print -u2 "$1"; exit 1; }
[[ -n "$root" && -d "$root" ]] || fail "MEEDYA_FFMPEG_LGPL_BUILD must name the unpacked FFmpeg archive folder (the one holding bin/ and 'FFmpeg Notices/')."
for name in ffmpeg-lgpl ffprobe-lgpl; do
    [[ -x "$root/bin/$name" ]] || fail "The FFmpeg archive has no runnable bin/$name."
    # The programs are scanned strictly for FDK AAC code, as the tool fetcher does.
    /usr/bin/python3 -I "$here/tool_pins.py" scan public "$root/bin/$name" \
        || fail "$name contains FDK AAC code, which the standard app must never carry (D-117, D-403)."
    # The build options the program reports: refuse GPL, non-free and version-3 builds.
    banner=$("$root/bin/$name" -hide_banner -version 2>&1) || fail "$name did not run."
    for refused in --enable-gpl --enable-nonfree --enable-version3; do
        [[ "$banner" != *"$refused"* ]] || fail "$name was built with $refused, which the standard app must never carry (D-403)."
    done
done
[[ -s "$root/FFmpeg Notices/SOURCE-OFFER.txt" ]] || fail "The FFmpeg archive has no 'FFmpeg Notices/SOURCE-OFFER.txt'."
# The notices: upstream licence texts may mention FDK AAC; a notice that says FDK AAC is included in this build is refused.
/usr/bin/python3 -I "$here/tool_pins.py" scan-notices "$root/FFmpeg Notices" || exit 1
print "FFmpeg archive at $root passed: no FDK AAC, no --enable-gpl/--enable-nonfree/--enable-version3, notices and source offer present."
