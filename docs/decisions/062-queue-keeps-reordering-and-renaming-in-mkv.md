# D-062 · Queued MKV jobs keep reordering tracks, and renaming when switched on

**Date:** 2026-12-01
**Status:** in force

**Question:** should queued MKV to MKV jobs keep the source track order and names?
**Answer:** leave it as it is now: the queue keeps reordering audio and subtitle tracks, and renames them when renaming is switched on in Settings.
**Rules out:** freezing track order or names for MKV outputs.
**Where:** `src/remux_helper.py`.
**Supersedes:** nothing.

**Issue:** [#130](https://github.com/MeedyaSuite/MacRemuxHelper/issues/130)
