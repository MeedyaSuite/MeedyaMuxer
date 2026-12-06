# D-146 · Long jobs show a percentage, the step and an honest time left, which is never made up

**Date:** 2026-12-04
**Status:** in force

**Question:** during a large 4K join the bar stayed tiny and nothing showed whether the app was working or stuck. What must every long job show? (#310)
**Answer:** the owner, 4 December 2026: a percentage beside every progress bar, the current step, movement inside long steps, elapsed time, and a constantly updating time left with the expected finish time, for the current job and the whole queue; say plainly when nothing advances for a long while, without stopping the job; keep VoiceOver from being flooded. Applied from the principles: the percentage only goes forward and reaches 100 only on success; steps are weighted by expected bytes; the time left is shown only when measured ("Estimating…" until then, and a step that cannot be estimated is named); speeds learned on this Mac are kept in the app's own settings.
**Rules out:** a made-up or frozen time left; a percentage that goes back; 100% on a failed or stopped job; stopping a job because it is slow; tests writing the real preferences.
**Where:** `src/job_progress.py` and its calls in `src/remux_helper.py`; `src/ProgressEstimate.swift`, `src/ProgressViews.swift`, `ElapsedNote` in `src/ResizableSheet.swift`; `tests/test_job_progress.py`.
**Supersedes:** nothing.

**Issue:** [#310](https://github.com/MeedyaSuite/MacRemuxHelper/issues/310)
