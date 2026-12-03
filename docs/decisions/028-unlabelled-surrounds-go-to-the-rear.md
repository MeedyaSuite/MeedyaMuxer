# D-028 · Unlabelled 5.1 PCM surrounds play from the rear speakers

**Date:** 2026-11-30
**Status:** in force

**Question:** when 6-channel PCM with no speaker names is joined into a 7.1 track, where should its surround pair play?
**Answer:** the rear speakers (what the app already does). The assistant had recommended the side speakers.
**Rules out:** moving them to the side speakers.
**Where:** `src/remux_helper.py` (`unnamed_surround`), unchanged.
**Supersedes:** nothing.

**Issue:** [#51](https://github.com/MeedyaSuite/MacRemuxHelper/issues/51)
