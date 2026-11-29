# D-014 · MP4 and MOV keep the main chapter list, after a warning

**Date:** 2026-11-29
**Status:** in force

**Question:** what happens when a file with several chapter sets or nested chapters is saved as MP4 or MOV, which hold one plain list?
**Answer:** keep the top level of the main set, say exactly what will be left out, and ask before writing.
**Rules out:** leaving chapters out without saying so; merging several sets into one overlapping list.
**Where:** `src/remux_helper.py` and `src/MacRemuxHelperApp.swift`; being implemented.
**Supersedes:** nothing.

**Issue:** [#41](https://github.com/MeedyaSuite/MacRemuxHelper/issues/41)
