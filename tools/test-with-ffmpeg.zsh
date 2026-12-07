#!/bin/zsh
# Run test modules against one chosen FFmpeg, with a scratch HOME and TMPDIR (D-200).
#   tools/test-with-ffmpeg.zsh /path/to/ffmpeg/bin test_joining test_mp4_edits
# With no modules the whole suite runs. The folder must hold ffmpeg and ffprobe. It is named to the app through
# MEEDYA_FFMPEG_DIR and put first on PATH, so the test files are made by the same FFmpeg that the app then runs.
set -eu
dir=${1:?"usage: $0 FFMPEG_DIR [test_module ...]"}; shift
[[ -x "$dir/ffmpeg" && -x "$dir/ffprobe" ]] || { echo "$dir must hold ffmpeg and ffprobe" >&2; exit 2 }
root=${0:A:h:h}
scratch=$(mktemp -d "${TMPDIR:-/tmp}/meedya-test.XXXXXX")
mkdir "$scratch/home" "$scratch/tmp"
echo "FFmpeg: $("$dir/ffmpeg" -version | head -1)"
cd "$root"
export HOME="$scratch/home" TMPDIR="$scratch/tmp" PYTHONPATH="$root/src:$root/tests" MEEDYA_FFMPEG_DIR="$dir" PATH="$dir:$PATH"
if (( $# )); then
  exec /usr/bin/python3 -B -m unittest "${@/#/tests.}"
fi
exec /usr/bin/python3 -B -m unittest discover -s tests
