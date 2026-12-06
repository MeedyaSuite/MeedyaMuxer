# D-151 · A denied Automation permission greys out Sleep, Restart and Shut down, with the reason and a way to allow it

**Date:** 2026-12-06
**Status:** in force

**Question:** what does the app show when macOS has not allowed it to control System Events, which the finish action needs? (#318)
**Answer:** the owner, 6 December 2026: the choices that are no longer possible are disabled, with a short plain reason beside them and a button that opens System Settings, Privacy & Security, Automation. The permission is read without asking (`AEDeterminePermissionToAutomateTarget` with `askUserIfNeeded` false, for `com.apple.systemevents`) when the Settings tab and the queue screen appear and whenever the app becomes active, so allowing it in System Settings takes effect without a restart. Not yet asked, or System Events not running, leaves the choices on and the first use asks. Denied disables Sleep, Restart and Shut down in Settings and in the queue screen's per-run menu; **Do nothing** always stays available. A saved choice that is no longer possible is shown as "(not available)", runs nothing at the end of the queue, and is never swapped for another action; the Run Log says why. VoiceOver reads the disabled state and the reason. The entitlement note of D-149 stands: `com.apple.security.automation.apple-events` rests on Apple's documentation, not on a measured need, and has not been tried in a notarised build.
**Rules out:** prompting for the permission from a screen that only displays it; silently falling back to a different action; hiding the choices without a reason; needing a restart after the permission changes.
**Where:** `AutomationStatus`, `CompletionAvailability` in `src/CompletionAction.swift`; `AutomationModel` and the General settings and queue menus in `src/MacRemuxHelperApp.swift`; `tests/completion_check.swift`, `tests/test_completion_action.py`.
**Supersedes:** nothing.

**Issue:** [#318](https://github.com/MeedyaSuite/MacRemuxHelper/issues/318)
