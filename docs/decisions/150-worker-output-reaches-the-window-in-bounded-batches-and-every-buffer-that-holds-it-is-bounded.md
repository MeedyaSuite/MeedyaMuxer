# D-150 · Worker output reaches the window in bounded batches, and everything that holds it is bounded

**Date:** 2026-12-06
**Status:** in force

**Question:** must progress, percentage and time left update in realtime without leaks or memory growth? (#310)
**Answer:** the owner, 6 December 2026. The worker emits progress as soon as it is measured and a sign of life every two seconds during a silent step. The app reads the worker's output away from the window and hands the window at most about eight batches a second: the newest progress, step, statistics and sign of life only, every line the app acts on in order, and up to 400 plain log lines a batch (the rest are in the worker's own log file). The Run Log kept in memory is capped, the estimator keeps a fixed number of measurements, time in the estimator only moves forward (a set-back clock or a sleeping Mac does not break it), and the reader stops with the job. This extends the progress decision before it. Proved with a harness that feeds a million lines and six hours of fake-clock progress and measures resident memory, and by `leaks` on it.
**Rules out:** one window update for each output line; an unbounded Run Log, history or sample list; a timer, observer or reading task with no teardown.
**Where:** `src/OutputPump.swift`, `src/ProgressEstimate.swift`, `src/job_progress.py`, the reading loop in `src/MacRemuxHelperApp.swift`; `tests/progress_flood_check.swift`, `tests/test_job_progress.py`.
**Supersedes:** nothing.

**Issue:** [#310](https://github.com/MeedyaSuite/MacRemuxHelper/issues/310)
