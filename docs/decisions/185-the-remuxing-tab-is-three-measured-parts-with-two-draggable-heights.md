# D-185 · The Remuxing tab is three measured parts: an Input Files list that follows its rows, Batch Defaults that takes the rest, and a bottom block with a draggable Run Log

**Date:** 2026-12-06
**Status:** in force

**Question:** how should the Remuxing tab share its height so that no file row is cut off and nothing needs a guess? (#348)
**Answer:** Three parts, with measured heights. (1) Input Files: a heading and a scrolling list whose height follows its rows, up to 45 percent of the column, and never less than the heading and one whole row (measured, not guessed); a divider changes it and the size is remembered (`paneSize.mainWindow.input`); double-click puts it back to following the rows. (2) Batch Defaults, with the stopped and waiting job lists under it, takes every remaining point, never less than 120, and scrolls when taller. (3) The bottom block (New Job Destination, status and buttons, then the Run Log) is its controls at their own height plus a Run Log of 130 points by default, at least 80; a divider changes the Run Log's height and it is remembered (`paneSize.mainWindow.bottom`). A remembered size is always brought back inside what the other parts need, and a list on its automatic size leaves a dragged Run Log its room. The window minimum height is 600. Behaviour and accessibility labels are kept ("Files to add", "Run Log height", and a new "Input Files height"). The Joining, Properties and Metadata tabs, which had a flexible part beside fixed controls, scroll as a whole when the window is shorter than their controls (the list and the report keep at least 120 points); the Queue tab already had minimums and is unchanged. Applied from the owner's request of 6 December 2026 and D-136 to D-139, not asked.
**Rules out:** a fixed guessed height per row; the old Run Log handle driven by a hand-kept height; a whole-column scroll for the Remuxing tab; squeezing a flexible part to nothing when the window is short.
**Where:** `src/MainWindowLayout.swift` (the sizing rules and `ThreePartColumn`), the Remuxing tab and the other tabs in `src/MacRemuxHelperApp.swift`, `BuildApp.command`; `tests/test_main_window_layout.py`, `tests/main_window_layout_check.swift`. Not yet reviewed, and no person has opened the window.
**Supersedes:** nothing (the Run Log handle of the Remuxing tab, written before the registers, is replaced).
**Refined by:** [D-560](560-the-run-log-sits-at-the-bottom-of-the-joining-queue-and-metadata-tabs-folds-away-and-can-open-in-its-own-window.md)

**Issue:** [#348](https://github.com/MeedyaSuite/MacRemuxHelper/issues/348)
