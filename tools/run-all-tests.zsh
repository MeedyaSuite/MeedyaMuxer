#!/bin/zsh
# Run the WHOLE test suite with every optional helper in place, so nothing skips for a set-up reason.
# Copyright © 2026 MWBM Partners. All rights reserved.
#   tools/run-all-tests.zsh [test_module ...]        (no modules = the whole suite; about 90 minutes)
# What it sets up, each with a clear message when something is absent (the tests then skip, and the end of the run says which):
#   MEEDYA_IAMFDEC       the built reference IAMF decoder (build/tool-builds/iamfdec-out/iamfdec, here or in the main checkout; or tools/build-iamfdec.zsh).
#   MEEDYA_P7_SCRATCH    two small made-up Dolby Vision 7 files (p7_two_true.mkv, p7_two_tracks.mkv), made here when missing, from ffmpeg + MP4Box + mkvmerge.
#   MEEDYA_LARGE_TESTS   set to 1 (about 5 GB of sparse files; set it to 0 beforehand to leave the big-file tests out).
#   AppleAudioCopy       compiled into this run's scratch folder (never into an app, signed or not) and named in MEEDYA_TEST_APPLE_HELPER, which the fast-start test reads; a helper already in build/MeedyaMuxer.app is used instead.
#   MEEDYA_3D_SAMPLE     only passed through if you set it to a real two-view MP4 or MOV (with two sample descriptions); it cannot be made up.
#   Plus FFmpeg         the private MeedyaMuxer Plus FFmpeg (every component, licence-restricted ones included: FDK AAC, x264, x265, zscale, libass, libbluray, SRT and the rest; D-333, D-423, D-499, D-500) is the FFmpeg for ALL tests
#                        (owner rule, 22 December 2026). Found in $MEEDYA_PLUS_FFMPEG_DIR, build/tool-builds/plus-ffmpeg-full/bin (made by tools/build-plus-ffmpeg.zsh), build/release/MeedyaMuxerPlus, build/test (here or in the main checkout);
#                        MEEDYA_PLUS_FFMPEG=0 turns it off. If it is absent, or lacks libx264/libx265 (the test files are made with them), the script says so and uses the FFmpeg on PATH.
#   zscale FFmpeg        a second pass runs the zscale-dependent test modules against another FFmpeg with libzimg, ONLY when the FFmpeg of pass 1 has no zscale (the Plus FFmpeg has it, so normally there is no second pass).
# How this file fits: it wraps tools/test-with-ffmpeg.zsh's idea (scratch HOME and TMPDIR, D-200) for the full run; the scratch HOME and TMPDIR are in place BEFORE any step runs a program, so the real home folder is never touched.
# The second pass (only without zscale) looks for an FFmpeg with zscale in this order: $MEEDYA_ZSCALE_FFMPEG_DIR, build/tool-builds/zscale-ffmpeg/bin (here or in the main checkout), Homebrew's keg-only ffmpeg-full, then PATH.
# Exit status: 0 only when both passes pass. Skips are listed by unittest at the end of each pass (-v output is in the log you redirect to).
# set -u: an unset variable is an error (no -e: the second pass must still run when the first fails).
set -u
# The repository root: ${0:A:h:h} is this script's absolute path with the file name, then tools/, removed.
root=${0:A:h:h}
# The main checkout (a worktree's git common dir is the main checkout's .git), used as a second place to find built tools.
main=$(cd "$root" && /usr/bin/git rev-parse --git-common-dir 2>/dev/null)
main=${main:A:h}
# Print a message on standard error with a fixed prefix.
say() { print -r -- "run-all-tests: $*" >&2 }
# Return the first existing executable among the arguments.
first_exec() { local c; for c in "$@"; do [[ -n "$c" && -x "$c" ]] && { print -r -- "$c"; return 0 }; done; return 1 }

# Scratch HOME and TMPDIR so the run cannot touch the real home folder (mktemp -d makes a unique folder). They are set FIRST, before any step below runs a program (swiftc, MP4Box, mkvmerge, ffmpeg), and the module search path goes with them (python -I would ignore PYTHONPATH).
scratch=$(mktemp -d "${TMPDIR:-/tmp}/meedya-all-tests.XXXXXX")
mkdir "$scratch/home" "$scratch/tmp"
export HOME="$scratch/home" TMPDIR="$scratch/tmp" PYTHONPATH="$root/src/engine:$root/tests"
# The worker writes its Run Logs here, never into the real ~/Library/Logs/MacRemuxHelper (D-561); the folder goes with the scratch folder.
export MEEDYA_LOG_DIR="$scratch/logs"
cd "$root"

# 1. The Plus FFmpeg: ffmpeg-fdk and ffprobe-fdk are linked as ffmpeg and ffprobe in a scratch folder, which is named in MEEDYA_FFMPEG_DIR and put first on PATH (before the steps below that make files with ffmpeg).
plusdir=
if [[ "${MEEDYA_PLUS_FFMPEG:-1}" != 0 ]]; then
  for d in "${MEEDYA_PLUS_FFMPEG_DIR:-}" "$root/build/tool-builds/plus-ffmpeg-full/bin" "$main/build/tool-builds/plus-ffmpeg-full/bin" "$root/build/release/MeedyaMuxerPlus/MeedyaMuxer.app/Contents/MacOS" "$main/build/release/MeedyaMuxerPlus/MeedyaMuxer.app/Contents/MacOS" \
           "$root/build/test/MeedyaMuxerPlus.app/Contents/MacOS" "$main/build/test/MeedyaMuxerPlus.app/Contents/MacOS"; do
    [[ -n "$d" && -x "$d/ffmpeg-fdk" && -x "$d/ffprobe-fdk" ]] && { plusdir=$d; break }
  done
  # The test files are made with libx264 and libx265, so a Plus FFmpeg without them cannot run the suite.
  if [[ -n "$plusdir" ]] && ! { "$plusdir/ffmpeg-fdk" -hide_banner -encoders 2>/dev/null | grep -qw libx264 && "$plusdir/ffmpeg-fdk" -hide_banner -encoders 2>/dev/null | grep -qw libx265 }; then
    say "The Plus FFmpeg at $plusdir has no libx264/libx265, which the tests need to make their video files; using the FFmpeg on PATH (rebuild Plus with tools/build-plus-ffmpeg.zsh)"
    plusdir=
  elif [[ -n "$plusdir" ]]; then
    mkdir "$scratch/plus-bin" && ln -s "$plusdir/ffmpeg-fdk" "$scratch/plus-bin/ffmpeg" && ln -s "$plusdir/ffprobe-fdk" "$scratch/plus-bin/ffprobe"
    export MEEDYA_FFMPEG_DIR="$scratch/plus-bin" PATH="$scratch/plus-bin:$PATH"
    say "Plus FFmpeg for all tests: $plusdir"
  else
    say "NOT FOUND: the Plus FFmpeg (ffmpeg-fdk and ffprobe-fdk, from tools/build-plus-ffmpeg.zsh or a MeedyaMuxerPlus app); using the FFmpeg on PATH, so tests that need its parts will skip"
  fi
fi

# 2. The reference IAMF decoder.
if [[ -z "${MEEDYA_IAMFDEC:-}" ]]; then
  dec=$(first_exec "$root/build/tool-builds/iamfdec-out/iamfdec" "$main/build/tool-builds/iamfdec-out/iamfdec") && export MEEDYA_IAMFDEC=$dec
fi
[[ -n "${MEEDYA_IAMFDEC:-}" ]] && say "IAMF decoder: $MEEDYA_IAMFDEC" || say "NOT FOUND: the reference IAMF decoder (run tools/build-iamfdec.zsh); the IAMF decoder tests will skip"

# 3. The big-file tests are on unless the person turned them off.
export MEEDYA_LARGE_TESTS=${MEEDYA_LARGE_TESTS:-1}
say "big-file tests: MEEDYA_LARGE_TESTS=$MEEDYA_LARGE_TESTS"

# 4. The Apple audio helper the fast-start test runs: an app's own copy is used when there is one (and never changed); otherwise it is compiled in the scratch folder, so nothing inside any app is created or changed.
helper="$root/build/MeedyaMuxer.app/Contents/MacOS/AppleAudioCopy"
if [[ ! -x "$helper" ]]; then
  helper="$scratch/apple-helper/AppleAudioCopy"
  mkdir -p "${helper:h}" "$scratch/swiftcache"
  /usr/bin/xcrun swiftc -parse-as-library -swift-version 5 -O -target "$(/usr/bin/uname -m)-apple-macos13.0" -module-cache-path "$scratch/swiftcache" \
    "$root/src/apple/AppleAudioCopy.swift" -o "$helper" || say "COULD NOT BUILD AppleAudioCopy; the Apple-copy fast-start test will skip"
fi
[[ -x "$helper" ]] && { export MEEDYA_TEST_APPLE_HELPER=$helper; say "AppleAudioCopy: $helper"; }

# 5. The two made-up Dolby Vision 7 files (a real profile 7 file needs a licensed encoder, so these carry the profile 7 record only).
p7=${MEEDYA_P7_SCRATCH:-$root/build/test-fixtures/p7}
if [[ ! -f "$p7/p7_two_true.mkv" || ! -f "$p7/p7_two_tracks.mkv" ]]; then
  ff=$(first_exec "$(command -v ffmpeg)"); mp4box=$(first_exec "$(command -v MP4Box)"); mkvm=$(first_exec "$(command -v mkvmerge)")
  if [[ -n "$ff" && -n "$mp4box" && -n "$mkvm" ]]; then
    mkdir -p "$p7"
    # One second of 10-bit HEVC picture, at the size given as the first argument, written to the file given as the second.
    mk() { "$ff" -v error -y -f lavfi -i "testsrc2=size=${1}:rate=24:duration=1" -pix_fmt yuv420p10le -c:v libx265 -x265-params "keyint=24:repeat-headers=1:log-level=error" "$2" }
    ( cd "$p7" && mk 640x360 a.hevc && mk 320x180 b.hevc \
      && "$mp4box" -add a.hevc:fps=24:dv-profile=7.06 -new dv_a.mp4 >/dev/null 2>&1 && "$mp4box" -add a.hevc:fps=24 -new plain_a.mp4 >/dev/null 2>&1 \
      && "$mp4box" -add b.hevc:fps=24 -new plain_b.mp4 >/dev/null 2>&1 \
      && "$mkvm" -o p7_two_true.mkv dv_a.mp4 plain_b.mp4 >/dev/null && "$mkvm" -o p7_two_tracks.mkv plain_a.mp4 dv_a.mp4 >/dev/null ) \
      || say "COULD NOT MAKE the Dolby Vision 7 files (needs ffmpeg with libx265, MP4Box and mkvmerge); that test will skip"
  else
    say "NOT FOUND: ffmpeg, MP4Box or mkvmerge, needed to make the Dolby Vision 7 files; that test will skip"
  fi
fi
[[ -f "$p7/p7_two_true.mkv" ]] && { export MEEDYA_P7_SCRATCH=$p7; say "Dolby Vision 7 files: $p7"; }
command -v dovi_tool >/dev/null || say "NOT FOUND: dovi_tool is not on PATH (it must be installed first); the Dolby Vision 7 test will skip"

# 6. The real 3D film: cannot be made up.
if [[ -n "${MEEDYA_3D_SAMPLE:-}" && -f "${MEEDYA_3D_SAMPLE}" ]]; then say "3D sample: $MEEDYA_3D_SAMPLE"
else unset MEEDYA_3D_SAMPLE; say "NOT SET: MEEDYA_3D_SAMPLE (a real two-view MP4 or MOV); the two real-film slice tests will skip"; fi

# Pass 1: the whole suite (or the named modules) with the FFmpeg on PATH.
say "pass 1: $(ffmpeg -version 2>/dev/null | head -1)"
if (( $# )); then /usr/bin/python3 -B -m unittest -v "${@/#/tests.}"; else /usr/bin/python3 -B -m unittest discover -v -s tests; fi
status1=$?

# Pass 2: the modules whose tests need zscale, against an FFmpeg that has it.
zdir=${MEEDYA_ZSCALE_FFMPEG_DIR:-}
if [[ -z "$zdir" ]]; then
  for d in "$root/build/tool-builds/zscale-ffmpeg/bin" "$main/build/tool-builds/zscale-ffmpeg/bin" /opt/homebrew/opt/ffmpeg-full/bin "${$(command -v ffmpeg):h}"; do
    [[ -x "$d/ffmpeg" && -x "$d/ffprobe" ]] && "$d/ffmpeg" -hide_banner -filters 2>/dev/null | grep -q zscale && { zdir=$d; break }
  done
fi
status2=0
if ffmpeg -hide_banner -filters 2>/dev/null | grep -q zscale; then
  say "pass 2 not needed: the FFmpeg used in pass 1 has zscale"
elif [[ -n "$zdir" ]]; then
  say "pass 2 (zscale): $zdir"
  MEEDYA_FFMPEG_DIR="$zdir" PATH="$zdir:$PATH" /usr/bin/python3 -B -m unittest -v tests.test_b84_suggest_pictures tests.test_chapter_pictures_grab
  status2=$?
else
  say "NOT FOUND: an FFmpeg with zscale (libzimg); the exact-colour comparison test will skip. See the notes at the top of this file."
fi
say "scratch folder left at $scratch (remove it by hand when done)"
exit $(( status1 != 0 || status2 != 0 ))
