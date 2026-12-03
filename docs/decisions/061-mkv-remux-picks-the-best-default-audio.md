# D-061 · An MKV to MKV remux may mark the best audio track as default

**Date:** 2026-12-01
**Status:** in force

**Question:** should an MKV to MKV remux ever change which audio track is marked as default?
**Answer:** yes: pick the best track, as before: within the original default language and role, spatial audio first, then more channels.
**Rules out:** keeping the source default marks when a better track of the same language and role exists.
**Where:** `src/remux_helper.py`.
**Supersedes:** D-058, in part: the default mark on audio tracks may change.

**Issue:** [#130](https://github.com/MeedyaSuite/MacRemuxHelper/issues/130)
