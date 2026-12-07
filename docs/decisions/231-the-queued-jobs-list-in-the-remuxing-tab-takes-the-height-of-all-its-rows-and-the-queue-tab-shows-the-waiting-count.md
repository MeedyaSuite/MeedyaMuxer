# D-231 · The Queued Jobs list in the Remuxing tab takes the height of all its rows, and the Queue tab shows the waiting count

**Date:** 2026-12-07
**Status:** in force

**Question:** The Remuxing tab showed only two of four waiting jobs, in a fixed-height box with empty space below it. How should it behave? (owner, 7 December 2026: "This should dynamically adjust where possible, allow the user to manually drag to give more space, or instead have queued tasks only in the Queued tab, with a Queued tasks counter/indicator in the tab name?")
**Answer:** Both ways that fit the existing layout (D-185). The Queued Jobs list in the Remuxing tab takes the height of all its rows; the middle part that holds it already scrolls and its dividers can be dragged to give it more room. The Queue tab's name shows the number of waiting jobs, for example "Queue (4)", and is plain "Queue" when nothing waits. Waiting jobs stay listed in both places.
**Rules out:** a fixed-height box for the waiting jobs; hiding waiting jobs from the Remuxing tab (not chosen, can be asked again).
**Where:** `pendingQueue(expanded:)` and the workflow tab picker in `src/MacRemuxHelperApp.swift`; `tests/test_main_window_layout.py`.
**Supersedes:** nothing.

**Issue:** [#387](https://github.com/MeedyaSuite/MacRemuxHelper/issues/387)
