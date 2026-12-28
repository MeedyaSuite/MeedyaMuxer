# D-560 · The Run Log sits at the bottom of the Joining, Queue and Metadata tabs, folds away and can open in its own window

**Date:** 2026-12-27
**Status:** in force

**Question:** Where should the Run Log (the text pane that says what the app is doing) show? There is one log for the whole app. It was always shown on Remuxing and Joining, sometimes on Metadata, and never on Queue or Properties.
**Answer:** Owner's choice, 26-27 December 2026: "Bottom of tabs, foldable + Open in Window". So: (1) the one shared log shows at the bottom of Joining, Queue and Metadata, can be folded away and dragged to another height, and the height is remembered; (2) Properties shows only a thin folded bar, because it needs its height, and one click opens the log; (3) every bar has an Open in Window button, so the log can sit on another screen; (4) Remuxing keeps its present layout (D-185 stands); (5) a failure in a tab's own work opens that tab's log.
**Rules out:** A separate log for each tab (one job runs at a time and jobs cross tabs); a Run Log tab that replaces the log on the tabs that have it now; a log that cannot be folded.
**Where:** `RunLogDock.swift` (the dock and the Run Log window), `MacRemuxHelperApp.swift`, `MainWindowLayout.swift`, `SettingsLayout.swift` (plan step A3 of `docs/plans/b110-runlog-and-join-review.md`); `tests/run_log_dock_check.swift`. Not yet reviewed, and no person has opened the window.
**Refines:** [D-185](185-the-remuxing-tab-is-three-measured-parts-with-two-draggable-heights.md), which still stand for everything else.
**Supersedes:** none.

**Issue:** [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
