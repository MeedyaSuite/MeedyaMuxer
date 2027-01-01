# D-638 · MKVToolNix joins HEVC clips with one setup without prepared copies, and the earlier way stays behind it

**Date:** 2027-01-01
**Status:** superseded in part by D-640 (a sound-only failure skips the earlier way)
**Superseded in part by:** D-640

**Question:** Can a join stop needing prepared copies of its clips, and what happens when that does not work?
**Answer:** When every clip is HEVC, all state the same setup data, no keyframe carries its own, no start is exact or re-compressed and no picture shapes differ, and MKVToolNix can be told to leave that setup data alone, the clips are appended as they are (applied, not asked: the file is checked as before). The owner asked for a way back, case by case: when a try without copies fails any check or errors, the join is next made the earlier way (MKVToolNix from prepared copies) if there is room for that then, then by FFmpeg stream copy as before; with no room it goes straight to FFmpeg. So nothing that joined before stops joining. The figure shown before the start is the one for the way without copies, and the log says which way was used and why the first one failed.
**Rules out:** weakening a check to avoid the copies; keeping a failed try's unfinished files; asking for the earlier way's room before starting.
**Implemented in:** `plain_setup_join`, `keeps_setup_as_is`, `keyframes_carry_setup`, `build_join` and `run_join_job` in `src/engine/remux_helper.py`; `join_space_estimate`.
**Supersedes:** nothing. It narrows the rule in `docs/plans/history/exact-starts.md` (4.3.5, 4.10.4) that every HEVC part MKVToolNix appends is given setup data in its keyframes.
**Related:** D-142, D-635, D-637.
**Issue:** #808
