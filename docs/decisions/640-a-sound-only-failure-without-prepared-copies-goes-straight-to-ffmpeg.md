# D-640 · A join without prepared copies that fails only on its sound goes straight to FFmpeg

**Date:** 2027-01-01
**Status:** in force

**Question:** Build 119 tries a join up to three ways: MKVToolNix without working copies, MKVToolNix with them, then FFmpeg. Some sound (AC-3 or DTS written by FFmpeg) fails the first method's sound check with or without copies. Should the app skip the second way when only the sound check failed?
**Answer:** The owner chose "Yes, skip it": for a sound-only failure the app goes straight to FFmpeg; the earlier way is still tried for any other kind of failure. How "sound only" is told (applied, not asked): the check refused a sound track's packet content, or its priming or end padding, on the first run, and FFmpeg can make the join. A timing or length refusal, a video refusal, a refusal after the copy-unchanged run, or a tool error is not certain enough and still goes the earlier way. The log says the earlier way was left out and why.
**Rules out:** skipping the earlier way when the kind of failure is not certain, or when FFmpeg cannot make the join; any change to what is checked.
**Implemented in:** `build_join` and `JoinMismatch` in `src/engine/remux_helper.py`; `tests/test_join_passes.py`.
**Supersedes:** D-638 in part (that every failed try without copies is next made the earlier way).
**Related:** D-638.
**Issue:** #808
