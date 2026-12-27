# D-574 · The join job ignores sound-hole results carried in the job and reads the sound itself

**Date:** 2026-12-27
**Status:** in force

**Question:** D-564 calls the real join the last guard against a hole in the sound, but the job trusted the 'no hole' results the app carried in the job for a file of the same size and time.
**Answer:** Applied from D-564's own words. The start of the job no longer uses the results carried in the job; it reads the sound packets itself. What the same run has just read is still re-used within the run. Check Clips and the review window keep using carried results while the file is unchanged.
**Rules out:** a stale carried result hiding a real hole from the job.
**Where:** join_blockers and require_joinable (use_carried) and run_join_job in src/engine/remux_helper.py; tests/test_join_sound_hole_check.py.
**Refines:** D-564.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
