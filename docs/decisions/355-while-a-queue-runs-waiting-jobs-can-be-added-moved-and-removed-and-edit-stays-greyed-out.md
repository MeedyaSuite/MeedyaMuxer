# D-355 · While a queue runs, waiting jobs can be added, moved and removed, and Edit stays greyed out

**Date:** 2026-12-12
**Status:** in force

**Question:** While the queue is running, can the person still add, move and remove jobs that are waiting? And can a job that is running be changed?
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. Yes, for waiting jobs: they can be added, moved and removed while the queue runs. The job that is running is fixed: it cannot be moved or removed. Edit stays greyed out during a run. D-315 point 7 gave this to build 82; it lands in build 84.
**Rules out:** Moving or removing the running job; opening Edit on a job while the queue runs.
**Where:** Build 84. Plan P6: the `!running` guards in the queue code are lifted, and `QueueJobRules.canMove(..., running:)` treats the running job as fixed. Tests in `tests/queue_jobs_check.swift` and `tests/test_queue_jobs.py`. GitHub #503 and #506.
**Refines:** [D-315](315-queued-joins-and-metadata-jobs-run-one-at-a-time-are-set-up-before-the-queue-runs-and-everything-is-asked-when-the-job-is-added.md).
**Supersedes:** none.
