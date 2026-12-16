# D-378 · A failed job can be put back in the queue with the answers it was added with

**Date:** 2026-12-13
**Status:** in force

**Question:** A job that stops goes back to waiting, but a job that fails is lost from the queue. Should a failed job be able to go back?
**Answer:** Yes, applied from the principles (never lose the only good copy of the person's work; nothing runs without being asked); the owner may veto. A failed row in Finished Jobs has a "Put Back in Queue" button. It puts the job at the end of the waiting list with the answers it was added with (D-350), and makes the same check a new job gets, so it is refused, with the reason, when another waiting or running job needs the same file or saves under the same output name. Nothing runs until the person presses Run Queue. The failed row also says why it failed in one plain sentence taken from the worker's last "failed:" line, without the technical error-type word.
**Rules out:** a failed job that cannot be tried again without adding it again; putting a job back past the clash check; running a job at once when it is put back.
**Where:** `src/QueueProgress.swift` (`FailureReason`, `FailedJobShelf`), `src/QueueJobs.swift` (`PutBack`), `src/MacRemuxHelperApp.swift` (`putBackInQueue`, the Finished Jobs list), tests `tests/queue_progress_check.swift` and `tests/queue_jobs_check.swift`; `docs/USER_GUIDE.md`.
**Refines:** [D-350](350-a-queued-job-is-asked-its-questions-when-it-is-added-and-a-run-now-job-is-asked-just-before-it-starts.md).
**Supersedes:** none.
**Refined by:** [D-387](387-build-85-queue-iamf-and-loudness-details-applied-from-the-principles.md) (put-back while a queue runs).
