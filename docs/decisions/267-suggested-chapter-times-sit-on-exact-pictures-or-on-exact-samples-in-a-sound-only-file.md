# D-267 · Suggested chapter times sit on exact pictures, or on exact samples in a sound-only file

**Date:** 2026-12-07
**Status:** in force

**Question:** How exact are the times of suggested chapters? (#294)
**Answer:** A picture-based suggestion (scene change, black) is the exact time of a picture taken from the file's own packet time stamps, never from FFmpeg's six-decimal text. A sound-based suggestion in a file with pictures goes to the picture at or before the sound time, so it never starts after the sound it marks. In a sound-only file it goes to the nearest whole sample. Times are kept to the nanosecond and rounded only when a format is written (D-235; D-127 "exact frame grabs"). Every suggestion therefore passes the not-on-a-frame check. Applied from those decisions; not asked.
**Rules out:** times from rounded display text; a suggestion that starts after the sound it marks.
**Where:** `src/chapter_signals.py` (picture times from `chapter_files.frame_times`) and `src/chapter_suggest.py` (`at_or_before`, `to_sample`); tests in `tests/test_chapter_signals.py` and `tests/test_chapter_suggest.py`.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
