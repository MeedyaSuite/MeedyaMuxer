# D-013 · Joins keep several chapter sets and nested chapters

**Date:** 2026-11-29
**Status:** in force

**Question:** can the app keep extra chapter sets (Matroska "editions") and chapters inside chapters, instead of refusing such files?
**Answer:** keep them. Sets are combined by position; a clip with fewer sets contributes its main set to the others. (The combining rule was chosen by the assistant, not asked.)
**Rules out:** flattening them, or refusing a join only because they are present. Ordered chapters and chapters linked to other files, tracks or commands are still refused.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.

**Issue:** [#41](https://github.com/MeedyaSuite/MacRemuxHelper/issues/41)

**Superseded in part by:** D-019
