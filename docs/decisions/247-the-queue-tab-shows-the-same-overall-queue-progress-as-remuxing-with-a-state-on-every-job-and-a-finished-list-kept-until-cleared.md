# D-247 · The Queue tab shows the same overall queue progress as Remuxing, a state on every job, and a finished list kept until cleared

**Date:** 2026-12-07
**Status:** in force

**Question:** The Queue tab showed only the running job and the waiting jobs, while the Remuxing tab already had a "Queue Progress" bar and a "1 of 7" line. What should the Queue tab show about the whole run? (owner, 7 December 2026, with screenshots of both tabs)
**Answer:** The Queue tab shows the same overall Queue Progress bar and "N of M · file" line as the Remuxing tab, drawn by one shared view so the two cannot disagree. Every row is marked Waiting, Running, Done, Failed or Stopped. Jobs that have finished stay in a Finished Jobs list with their result until the person presses Clear Finished. The "Whole queue: ... left" time line stays. The overall percentage counts finished jobs fully and the running job by its own progress, weighted by the size of each input file when every size is known, and equally otherwise. The rules are a small pure Swift type (`QueueProgressMath`) that is checked without a window.
**Rules out:** a second, separate copy of the progress logic for the Queue tab; finished jobs disappearing by themselves when the next run starts; colour as the only sign of a job's state.
**Where:** `src/QueueProgress.swift`; `QueueOverallProgressView` and `JobStateBadge` in `src/ProgressViews.swift`; the Queue tab, `finishedJobsList` and `updateQueueProgress` in `src/MacRemuxHelperApp.swift`; `tests/queue_progress_check.swift`, `tests/test_queue_progress.py`; `docs/USER_GUIDE.md`, Queue.
**Supersedes:** nothing.

**Issue:** [#404](https://github.com/MeedyaSuite/MacRemuxHelper/issues/404)
