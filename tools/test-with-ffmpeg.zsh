#!/bin/zsh
# Run test modules against one chosen FFmpeg, with a scratch HOME and TMPDIR (D-200).
# Copyright © 2026 MWBM Partners. All rights reserved.
#   tools/test-with-ffmpeg.zsh /path/to/ffmpeg/bin test_joining test_mp4_edits
# With no modules the whole suite runs. The folder must hold ffmpeg and ffprobe. It is named to the app through
# MEEDYA_FFMPEG_DIR and put first on PATH, so the test files are made by the same FFmpeg that the app then runs.
# How this file fits: D-200 says the app is tested against the FFmpeg versions named in src/engine/ffmpeg_choice.py. This script runs
# the unittest modules in tests/ with a chosen FFmpeg build first on PATH and named in MEEDYA_FFMPEG_DIR, with a scratch HOME and
# TMPDIR so the run cannot touch the real home folder or leave files in the real temporary folder.
# Arguments: 1 = folder holding ffmpeg and ffprobe; the rest = test module names (without tests. or .py). Exit status 2 when the
# folder does not hold both programs; otherwise the exit status of the test run (the script is replaced by Python with exec).
# Limit: the scratch folder under TMPDIR (named meedya-test.XXXXXX) is NOT deleted afterwards, because exec leaves no chance to
# clean up; remove them by hand if they pile up.
# set -e: stop at the first failing command; -u: an unset variable is an error.
set -eu
# The first argument or a usage error: ${1:?text} stops the script with that text if $1 is empty; then shift drops it so the remaining arguments are the test modules.
dir=${1:?"usage: $0 FFMPEG_DIR [test_module ...]"}; shift
# Both programs must be present and runnable, otherwise print a message on standard error and exit 2.
[[ -x "$dir/ffmpeg" && -x "$dir/ffprobe" ]] || { echo "$dir must hold ffmpeg and ffprobe" >&2; exit 2 }
# The repository root: ${0:A:h:h} is this script's absolute path (A), with the file name removed twice (h:h): tools/ and then its parent.
root=${0:A:h:h}
# Make a unique scratch folder (mktemp -d) under TMPDIR, or /tmp if it is not set.
scratch=$(mktemp -d "${TMPDIR:-/tmp}/meedya-test.XXXXXX")
# Fresh empty HOME and TMPDIR folders inside it.
mkdir "$scratch/home" "$scratch/tmp"
# Show which FFmpeg is about to be tested (first line of its -version output).
echo "FFmpeg: $("$dir/ffmpeg" -version | head -1)"
# Run from the repository root so tests.<module> names resolve.
cd "$root"
# Environment for the tests: scratch HOME and TMPDIR; PYTHONPATH with src/engine and tests (python -I would ignore it, so it is not used); MEEDYA_FFMPEG_DIR so the app finds the same FFmpeg; and that folder first on PATH so test files are made by the same FFmpeg.
export HOME="$scratch/home" TMPDIR="$scratch/tmp" PYTHONPATH="$root/src/engine:$root/tests" MEEDYA_FFMPEG_DIR="$dir" PATH="$dir:$PATH"
# With arguments: run only those modules.
if (( $# )); then
  # exec replaces this shell with Python (-B: write no bytecode files); the pattern ${@/#/tests.} puts tests. in front of every argument.
  exec /usr/bin/python3 -B -m unittest "${@/#/tests.}"
fi
# No arguments: discover and run every test in the tests folder.
exec /usr/bin/python3 -B -m unittest discover -s tests
