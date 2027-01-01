# D-636 · A join's space figure is rounded up to the next 5 GB

**Date:** 2027-01-01
**Status:** superseded in part by D-637 (the rechecks before large steps) and D-639 (other jobs are rounded too)
**Superseded in part by:** D-637, D-639

**Question:** Should a join's space estimate carry an extra buffer?
**Answer:** The owner suggested rounding the estimate up to the nearest 5 GB for extra buffer ("56GB, but we can guesstimate around 60GB is needed"). Applied to every figure a join shows and asks for: before it starts, in Join Check, the usual-way figure and the rechecks before large steps. Reading applied, not asked: a need under 5 GB is left exact, so a tiny join is not refused on a small drive.
**Rules out:** rounding down; rounding the free space or the finished size; rounding the space checks of jobs that are not joins.
**Implemented in:** `rounded_need` in `src/engine/join_space.py`; `require_room`, `join_check_space` and `run_join_job` in `src/engine/remux_helper.py`.
**Supersedes:** nothing.
**Related:** D-142, D-633, D-635.
**Issue:** #803
