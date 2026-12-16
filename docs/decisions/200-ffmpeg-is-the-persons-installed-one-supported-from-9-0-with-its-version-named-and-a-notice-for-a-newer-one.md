# D-200 · FFmpeg is the person's installed one: 9.0.x and later are supported, the version is named in the Run Log and Set Up Tools, and a version newer than the newest tested gets a notice that never blocks

**Date:** 2026-12-06
**Status:** in force (the owner may change it; applied from the owner's principles of flexible, sensible behaviour)

**Question:** MeedyaMuxer does almost all its work with the FFmpeg that the person installs themselves (Homebrew, which updates it whenever the person runs `brew upgrade`). FFmpeg 9.1 came out in late November 2026 and 86 tests failed on it (#361, #362). Should the app keep using the installed FFmpeg, refuse an untested version, or ship its own tested copy of FFmpeg?
**Answer:** Keep using the installed FFmpeg. Support 9.0.x and later. Name the version in the Run Log of every remux and join and in Set Up Tools. When the version is newer than the newest one the tests have been run against (`NEWEST_TESTED` in `src/ffmpeg_choice.py`, the one place that number is kept), say so once in the Run Log as a notice ("has not been tested with this version of MeedyaMuxer; every job is still checked, and a job that fails its checks is not saved") and carry on. A version older than 9.0 gets a notice too, and an unrecognisable one (a build from the FFmpeg development branch). Raise `NEWEST_TESTED` only after the failing-module run of `docs/plans/ffmpeg-91.md` has passed on that version. The tests may be run against a second FFmpeg by naming its folder in `MEEDYA_FFMPEG_DIR` (`tools/test-with-ffmpeg.zsh`); the app also honours the variable, looking in that folder first. The tests must not depend on a fault of one FFmpeg version.
**Rules out:** refusing to run with an untested version (people would meet the refusal after every Homebrew update); a version switch inside the app's logic (every fix accepts both behaviours); bundling FFmpeg now (about 60 to 80 MB, GPL source obligations, security fixes taken over, signing; the FFmpeg-complete project is not ready). Bundling stays a separate, later question.
**Where:** `src/ffmpeg_choice.py`, `tool()` and `report_ffmpeg_choice()` in `src/remux_helper.py`, `find()` in `src/media_analysis.py`, `tools/test-with-ffmpeg.zsh`, `tests/test_ffmpeg_choice.py`.
**Supersedes:** nothing.

**Issues:** [#361](https://github.com/MeedyaSuite/MacRemuxHelper/issues/361), [#362](https://github.com/MeedyaSuite/MacRemuxHelper/issues/362)
**Superseded in part by:** D-403 (no bundling now).
