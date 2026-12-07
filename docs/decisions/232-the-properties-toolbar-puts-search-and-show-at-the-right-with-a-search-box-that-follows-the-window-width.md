# D-232 · The Properties toolbar puts Search and Show at the right, with a search box that follows the window width

**Date:** 2026-12-07
**Status:** in force

**Question:** In the Properties tab the Search box sat against the last view tab, and its focus outline overlapped that tab. (owner, 7 December 2026: more space between the tabs and Search; "Maybe Search and Show dropdown should be right justified on that same line, with the search field itself also being responsive based on window width/area".)
**Answer:** The controls have a 16-point gap. A flexible space pushes the search box, its match count and the Show menu to the right edge of the same line. The search box is 120 points wide at the least, 240 by default and 320 at the most, so it follows the window width, with room around it for its focus outline.
**Rules out:** a search box fixed against the tabs; a second line for Search.
**Where:** `PropertiesControls` in `src/PropertiesView.swift`; `tests/test_properties_view.py`.
**Supersedes:** nothing.

**Issue:** [#389](https://github.com/MeedyaSuite/MacRemuxHelper/issues/389)
