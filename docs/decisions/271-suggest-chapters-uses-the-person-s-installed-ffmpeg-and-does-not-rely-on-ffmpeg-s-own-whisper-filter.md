# D-271 · Suggest Chapters uses the person's installed FFmpeg and does not rely on FFmpeg's own whisper filter

**Date:** 2026-12-07
**Status:** in force

**Question:** Which FFmpeg does chapter analysis use, and may it rely on newer FFmpeg features such as the whisper filter? (#294)
**Answer:** The person's own installed FFmpeg that the worker found (D-200), through the filters every supported version has (`scale`, `select` with the scene score, `blackframe`, `metadata`, `astats`, `ametadata`). FFmpeg's `whisper` filter exists only in some builds (it is not in the Homebrew FFmpeg 9.1 measured for the plan), so nothing relies on it. Applied from D-200; not asked.
**Rules out:** a feature that works only in some FFmpeg builds; bundling a separate FFmpeg for analysis.
**Where:** `picture_graph` and `SOUND_FILTER` in `src/chapter_signals.py`.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
