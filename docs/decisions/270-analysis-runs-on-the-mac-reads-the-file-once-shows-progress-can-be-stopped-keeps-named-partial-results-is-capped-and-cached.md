# D-270 · Analysis runs on the Mac, reads the file once, shows progress, can be stopped, keeps named partial results, is capped and cached

**Date:** 2026-12-07
**Status:** in force

**Question:** How is the file read for suggestions? (#294)
**Answer:** On the Mac, with the worker's own FFmpeg process at the lowest scheduling priority, once per range: one pass for pictures (scene score, black share, a 16 by 9 grey signature) and one for the sound (loudness every 10 ms). Progress lines follow D-146 and reach the window in bounded batches (D-150). Stop (SIGTERM) ends FFmpeg, keeps what was read as a named partial result ("for the first 41 minutes only", as D-192 does) and removes every temporary file. A run with no progress for 60 s is stopped. Output is read line by line with caps. Results go into a cache of numbers only: at most 20 entries or 500 MB, least recently used first, complete results only (D-192, D-022). Applied from those decisions; not asked. One deviation from the plan's wording, recorded plainly: the picture pass and the sound pass are two FFmpeg runs, not one, because both print to standard output; the file is still read once for each kind of signal.
**Rules out:** reading the file again for every slider change; an analysis that cannot be stopped; unbounded output or cache.
**Where:** `src/chapter_signals.py`, the worker commands `--chapter-analyse` and `--chapter-suggest` in `src/remux_helper.py`, `ChapterWorker.stream` in `src/ChapterEditor.swift` with `src/ChapterWorkerStream.swift`; tests in `tests/test_chapter_signals.py`, `tests/test_chapter_suggest_commands.py` and `tests/test_chapter_stream.py`.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
