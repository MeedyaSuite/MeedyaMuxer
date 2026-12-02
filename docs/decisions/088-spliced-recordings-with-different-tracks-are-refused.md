# D-088 · A spliced recording whose second part has fewer or different tracks is refused before anything is saved

**Date:** 2026-12-02
**Status:** in force

**Question:** when one recording holds two recordings end to end (a splice) and the second part has fewer or different tracks than the first (for example one sound track instead of two), what should the app do? (#179.)
**Answer:** applied from the owner's principles ("never publish a wrong file"; "when unsure change nothing"; preferences become settings with the safe default), not asked. The app keeps refusing, before anything is saved, and says why. Nothing changes from today. Letting a track end where the first recording ends, or filling the gap with silence, may be offered later as settings; the safe default stays "refuse".
**Rules out:** guessing which track of the second part pairs with which track of the first; ending a track early or adding silence without the user having chosen it.
**Where:** the splice check in `src/remux_helper.py` (P30), already built; no code change.
**Supersedes:** nothing.

**Issue:** [#179](https://github.com/MeedyaSuite/MacRemuxHelper/issues/179)
