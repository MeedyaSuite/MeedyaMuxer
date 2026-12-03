# D-099 · A join that would put MP2 sound into MP4 is refused at the start, with the reason

**Date:** 2026-12-02
**Status:** in force

**Question:** two clips with MP2 sound (a kind of sound used on DVDs and older television recordings) joined into MP4 stopped at the last check with "Track 2 changed its codec name". What should Joining do? (#203)
**Answer:** applied from the owner's principles "never publish a wrong file" and "when unsure change nothing", after a measured fact, not asked. FFmpeg 9.0.2's MP4 writer stores MP2 as plain MPEG audio, so the finished file's sound is a different codec from the clip's. This app's rule for MP4 (in `plain_copy.CONTAINERS`) already leaves MP2 out. MOV and MKV hold it unchanged and join as before. So the join check and the join itself now stop before anything is written, name the clip, and say to choose MKV or MOV or to convert the sound. Sound that the user has chosen to convert is not refused, because it is no longer the MP2 that was read.
**Rules out:** carrying MP2 into MP4 under another name; a refusal only at the last check after the work is done.
**Where:** `refuse_sound_mp4_cannot_hold` in `src/remux_helper.py` (called from `run_join_check` and `run_join_job`); `tests/test_issues_203_204.py`.
**Supersedes:** nothing.

**Issue:** [#203](https://github.com/MeedyaSuite/MacRemuxHelper/issues/203)
