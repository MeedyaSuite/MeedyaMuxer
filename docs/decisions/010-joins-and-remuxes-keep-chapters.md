# D-010 · Joins and remuxes keep chapters, and name the stretches without them

**Date:** 2026-11-29
**Status:** in force

**Question:** what happens to chapters, and to clips that have none?
**Answer:** chapters are retained in remuxes and joins. A clip without chapters gets one named by position: Opening, Part N or Closing.
**Rules out:** dropping chapter information.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.

**Issue:** [#37](https://github.com/MeedyaSuite/MacRemuxHelper/issues/37)
