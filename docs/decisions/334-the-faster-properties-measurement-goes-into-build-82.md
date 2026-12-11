# D-334 · The faster Properties measurement goes into build 82

**Date:** 2026-12-11
**Status:** in force

**Question:** Where should the faster "Measure whole file" (#525) go: about 1½ minutes instead of 3¼ on the measured file, same results, with stages and time left shown?
**Answer:** Into build 82 ("Add it to build 82"). Applied from the principles: the hardware decoder is used only with a full software re-run whenever it reports any failure or its picture count disagrees, so reports are as before.
**Rules out:** publishing build 82 without it, unless decided again; a faster path that changes what is reported.
**Where:** build 82; `src/media_analysis.py`.
**Supersedes:** none.

**Issue:** [#525](https://github.com/MeedyaSuite/MeedyaMuxer/issues/525)
