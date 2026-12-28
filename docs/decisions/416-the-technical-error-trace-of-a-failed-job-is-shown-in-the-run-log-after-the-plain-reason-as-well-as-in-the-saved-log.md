# D-416 · The technical error trace of a failed job is shown in the Run Log after the plain reason, as well as in the saved log

**Date:** 2026-12-14
**Status:** in force

**Question:** When a job fails, the program's own error trace (the list of steps the code was in when it failed) was removed from the Run Log in build 85 and kept only in the saved log. Should the Run Log show it again?
**Answer:** Owner's choice, 14 December 2026 (question tool): yes. The Run Log shows the plain failure line first, then "Technical details for support:", then the trace with every line indented by four spaces. The saved log has it too. The failed job's row still shows only the plain reason: the app ignores indented lines when it picks the reason, so a trace line can never become the reason.
**Rules out:** showing the trace before the plain line; letting a trace line be taken as the row's reason; leaving file text in the trace able to pose as a protocol line (the trace is cleaned like every other line).
**Where:** `src/remux_helper.py` (`report_failure`), `src/QueueProgress.swift` (`FailureReason.isFinalFailureLine`), `tests/test_d416_failure_trace.py`, `tests/queue_progress_check.swift`, `docs/USER_GUIDE.md` (Run Log); GitHub #560 item 9.
**Refines:** none.
**Supersedes:** none.
**Refined by:** [D-561](561-the-run-log-holds-a-header-a-plain-summary-and-each-line-once-and-a-failed-job-says-its-reason-in-the-status-line.md)
