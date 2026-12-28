# D-460 · The Live Activity card says how the run ended, and refreshes for a new job name or waiting count

**Date:** 2026-12-17
**Status:** in force

**Question:** What does the Live Activity show when a run is stopped or a job fails, and when is the card refreshed? (The owner asked on 17 December 2026 to finish the Dynamic Island support; the two faults were already listed in issue #599. Built by a Sonnet builder; not yet reviewed.)
**Answer:**
- The last card reads **Stopped** when the person stopped the run, **Failed** when a job failed and none was saved, **N failed** when some were saved and N failed, **Needs review** when nothing failed but a job stopped for details to look at, and **Done** otherwise. The counts are the ones the queue's finish action already uses (`QueueOutcome`, D-152). Only a Done card is shown at 100 percent; the others keep the percent the run had reached. A run in which no job ran is removed without a last card.
- A running card is sent when anything on it changed: the job's name, the whole percent or the waiting count, still at most once a second. A change inside that second is held and sent at the next allowed moment. No card is sent between two jobs.
**Rules out:** a last card that says Done or jumps to 100 percent after a stop or a failure; refreshing only when the percent changes; dropping a change because it came too soon.
**Where:** `src/apple/LiveActivityState.swift`, `src/apple/LiveActivityBridge.swift`, `src/apple/LiveActivityWidget.swift`, `src/apple/MacRemuxHelperApp.swift`, `tests/test_live_activity.py`, `tests/live_activity_state_check.swift`, issue #599.
**Supersedes:** only the "Done" card sentence, the throttle rule and the "Known small gaps" in [D-441](441-the-live-activity-is-built-for-macos-27-3-and-later-with-its-switch-off-until-seen-on-real-hardware.md). The rest of D-441 stands, including the switch being off by default.
**Refines:** [D-441](441-the-live-activity-is-built-for-macos-27-3-and-later-with-its-switch-off-until-seen-on-real-hardware.md).
