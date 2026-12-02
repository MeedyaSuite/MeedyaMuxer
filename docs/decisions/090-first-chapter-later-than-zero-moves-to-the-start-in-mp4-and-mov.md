# D-090 · In MP4 and MOV, a first chapter that starts later than zero is moved to the start and the Run Log says so

**Date:** 2026-12-02
**Status:** in force

**Question:** an MP4 or MOV chapter list begins at the start of the file. What does a remux do when the source's first chapter starts later (for example 1.5 s in)? (#127; D-056 covers gaps between chapters.)
**Answer:** applied from D-056 and the owner's principles ("when unsure change nothing but report"), not asked. The first chapter starts at 0, keeps its name and its end, and the Run Log names the chapter and the time it started. Before this, a start under one second was moved without a word and a start of a second or more stopped the job with nothing saved. The checks expect the moved start and nothing else.
**Rules out:** stopping the job only because the first chapter starts late; moving a chapter start without saying; adding an extra chapter in a plain remux (joins already add an "Opening" chapter, which is a different route).
**Where:** `remux` in `src/remux_helper.py` (`first_chapter_moved`); `tests/test_triage_fixes.py`.
**Supersedes:** nothing.

**Issue:** [#127](https://github.com/MeedyaSuite/MacRemuxHelper/issues/127)

**Superseded in part by:** D-091
