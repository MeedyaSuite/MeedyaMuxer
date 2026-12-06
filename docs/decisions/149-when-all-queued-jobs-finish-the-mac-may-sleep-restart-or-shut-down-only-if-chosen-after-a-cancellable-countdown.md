# D-149 · When all queued jobs finish the Mac may sleep, restart or shut down, only if chosen, after a cancellable countdown

**Date:** 2026-12-06
**Status:** in force

**Question:** may the app put the Mac to sleep, restart or shut it down when the queue is finished? (#318)
**Answer:** the owner, 6 December 2026: yes, as an option that is off by default (General, "When all queued jobs finish": Do nothing, Sleep, Restart, Shut down; the queue screen can choose for one run). It acts only after the whole queue has run, never after a stopped queue or from a single remux or join, only if every job succeeded unless "Also if some jobs failed" (off by default) is ticked, and never while a job runs, jobs wait, chapter changes are unsaved or open, metadata changes are unsaved, or a file's window is open (looked at again after the countdown). A countdown of 60 seconds in a window with Cancel as the default button, read to VoiceOver at the start and at 30 and 10 seconds, and a notification, come first. It then asks macOS through System Events with an Apple event (the Automation permission, `NSAppleEventsUsageDescription`, and the apple-events entitlement in the signature); if the permission is refused it does nothing and says how to allow it. No password, no `shutdown` command and no force-quitting: macOS asks other apps to save, and if the restart or shut down is cancelled there, the Run Log says so. It also runs on battery: the person chose it, and a Mac that stays awake on battery for the sake of a queue is the worse outcome.
**Rules out:** acting by default; acting after Stop; acting on unsaved work; `sudo`, `shutdown(8)` or killing apps; acting without a way to cancel; running the system action in a test.
**Where:** `src/CompletionAction.swift`; `finishQueue`, `CompletionAlerts` and the settings in `src/MacRemuxHelperApp.swift`; `src/MeedyaMuxer.entitlements`, `BuildApp.command`; `tests/completion_check.swift`, `tests/test_completion_action.py`.
**Supersedes:** D-095, in part: its "no entitlements" statement. The app now carries one entitlement, `com.apple.security.automation.apple-events`, because Apple documents that a hardened-runtime app may send Apple events only with it. That is a documented requirement and not a measured need; it has not been tried in a notarised build, and a person must confirm that the build still notarises and that the permission prompt appears.

**Issue:** [#318](https://github.com/MeedyaSuite/MacRemuxHelper/issues/318)

**Superseded in part by:** D-152
