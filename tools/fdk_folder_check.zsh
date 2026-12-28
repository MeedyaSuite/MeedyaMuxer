# Checks a folder of the private Plus FFmpeg before anything is built (S4 of b111; D-333, D-436, D-508). Sourced by tools/make_test_build.zsh.
# Copyright © 2026 MWBM Partners. All rights reserved.

# What is missing from a Plus FFmpeg folder, as plain lines (nothing printed when it is complete). The folder may keep the programs in it
# or in its bin/ (the full build does).
# Input: the folder. Output: one line per missing thing on stdout. Side effects: none (reads only).
fdk_folder_missing() {
    # The folder given, and where its programs are.
    local dir=$1 bin=$1
    # The full build keeps the programs in bin/.
    [[ ! -x "$dir/ffmpeg-fdk" && -x "$dir/bin/ffmpeg-fdk" ]] && bin="$dir/bin"
    # A folder that is not there at all.
    if [[ ! -d "$dir" ]]; then print -r -- "the folder $dir does not exist"; return 0; fi
    # The encoder program.
    [[ -x "$bin/ffmpeg-fdk" ]] || print -r -- "ffmpeg-fdk is missing"
    # Its partner (D-436): the Plus copy check needs both.
    [[ -x "$bin/ffprobe-fdk" ]] || print -r -- "ffprobe-fdk is missing"
    # The licence folder.
    [[ -d "$dir/FDK Licenses" ]] || print -r -- "the FDK Licenses folder is missing"
    # libdvdcss (D-508): linked into ffmpeg-fdk, with its licence file in the licence folder.
    if [[ -x "$bin/ffmpeg-fdk" ]] && ! /usr/bin/grep -qa -e 'dvdcss_open' "$bin/ffmpeg-fdk"; then print -r -- "ffmpeg-fdk has no libdvdcss (D-508)"; fi
    # Its licence file.
    [[ -f "$dir/FDK Licenses/libdvdcss-COPYING-GPLv2.txt" ]] || print -r -- "FDK Licenses/libdvdcss-COPYING-GPLv2.txt is missing (D-508)"
}
