# D-286 · A join whose copy-unchanged MKVToolNix run misplaces end-padded sound goes to the FFmpeg route, and the overlap check is not weakened

**Date:** 2026-12-07
**Status:** in force

**Question:** The `join_speed` test case `aud` (#364) failed: the join fell back to FFmpeg stream copy instead of staying on MKVToolNix. Should the app's overlap check be loosened or compensated for, or is the fallback right?
**Answer:** Applied from the owner's principles (never weaken a check; the fallback is the right behaviour), not asked. MKVToolNix 104's copy-unchanged mode takes the end padding of the last sound packet off the block length a second time (FFmpeg 9.1 writes that padding), so it starts the next section about 11 ms early and the sound overlaps. The overlap check is right to catch it and the FFmpeg route gives a verified, correct file. The `aud` test now uses sound that ends on a whole AAC frame (no padding) and a new test pins the end-padded case: the join must be verified with matching pictures and sound packet count, and must go to FFmpeg whenever mkvmerge itself misplaces the section. This applies the rule that a check is never weakened and supersedes none.
**Rules out:** loosening the 6 ms allowance; measuring played length instead of written length for this case; moving later sections with `--sync` (it leaves a block length of 0 in the file and still needs the check weakened); a change in `src/` for this.
**Where:** `tests/test_join_speed.py` (`MkvToolNixPassthroughTests`).
**Supersedes:** none.

**Issue:** [#364](https://github.com/MeedyaSuite/MacRemuxHelper/issues/364)
