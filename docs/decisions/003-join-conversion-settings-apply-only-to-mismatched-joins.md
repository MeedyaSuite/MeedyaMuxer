# D-003 · Special Dolby conversion settings apply only to joins with mismatched tracks

**Date:** 2026-11-29
**Status:** in force

**Question:** where do the changed Dolby settings (bit rate, no dynamic range compression when decoding) apply?
**Answer:** only to joins, and only when the track formats do not all match and the user has to intervene.
**Rules out:** applying those settings to ordinary remuxing, companions, or joins whose tracks already match.
**Where:** `src/remux_helper.py`: `convert_join_audio` and its helpers, reached only from `run_join_job` with an approved choice.
**Supersedes:** nothing.

**Issue:** [#33](https://github.com/MeedyaSuite/MacRemuxHelper/issues/33)
