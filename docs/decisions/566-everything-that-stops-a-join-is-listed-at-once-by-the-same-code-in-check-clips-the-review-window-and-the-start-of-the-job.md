# D-566 · Everything that stops a join is listed at once, by the same code in Check Clips, the review window and the start of the job

**Date:** 2026-12-27
**Status:** in force

**Question:** The check stopped at the first problem, so a second problem showed only after the first was fixed. And some problems were found only after the job had started (a lossless sound choice for a track with a gap, even in MKV; a trimmed clip with DVD picture subtitles; a trimmed clip with two video tracks; trimmed Opus sound without MKVToolNix).
**Answer:** Applied from the owner's request for one early check (plan `docs/plans/b110-join-aspect-and-label-refusals.md`, sections 4 and 5), not a new product choice. One function, `join_blockers`, lists every blocker in plain words with the one-click fixes that would clear it (`useMKV`, `chooseFolder`, `useWholeClip`, `leaveOutTrack`, `removeClip`). Check Clips, the review window's data and the start of the job (before any working folder exists) all call it through `require_joinable`, so they cannot disagree. It stops early only when a file cannot be read, and still names every unreadable file. The refusal line `MEEDYA_JOIN_REFUSED=<token>:{json}` keeps its old fields and gains `blockers`, a list of `{reason, kind, clip, track, fixes}`; an older app still reads `reason`, `kind` and `useMKV`. The hole look of D-564 is part of the same function, one blocker for each clip.
**Rules out:** a second copy of any check; stopping at the first problem; finding the listed problems only after the job has started.
**Not built here (issues):** the app's list and buttons (step J5); a chosen lossless answer given track by track is still judged by the job; "no sound inside the chosen section" (row 9) and "a format MP4 or MOV cannot hold" (row 7) stay in the job; "shorter clip judged on the whole length" (row 11) is covered by D-569.
**Where:** `join_blockers`, `require_joinable`, `join_blocker`, `JoinBlocked`, `join_trim_blockers`, `join_lossless_blockers`, `join_lossless_gap_line`, `read_join_inputs`, `check_join_clip_input`, `join_refusal_line`, `run_join_check`, `run_join_job` in `src/engine/remux_helper.py`; `tests/test_join_blockers.py`.
**Refines:** D-522, D-535, D-539, D-564.
**Supersedes:** none.
**Refined by:** [D-571](571-the-early-sound-gap-check-for-a-lossless-answer-counts-only-gaps-inside-the-kept-section-of-a-trimmed-clip.md) (the early sound gap check for a lossless answer counts only gaps inside the kept section of a trimmed clip).
**Refined by:** [D-570](570-the-app-reads-the-workers-lines-exactly-as-the-worker-writes-them-and-shows-every-join-blocker-with-one-button-for-each-fix.md) (the app lists every blocker with one button for each fix).

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725)
