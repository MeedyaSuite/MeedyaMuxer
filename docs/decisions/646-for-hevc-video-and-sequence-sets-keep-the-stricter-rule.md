# D-646 · For HEVC video and sequence sets, keep the stricter rule

**Date:** 2027-01-02
**Status:** in force

**Question:** The one check of D-643's fix did not pass (#811): with made-up HEVC clips, a join could lose the whole second clip and still be reported as a success, where build 121 joined it correctly. What should happen?
**Answer:** The owner chose to restore build 121's rule for this case and keep the rest of D-643. When an earlier HEVC clip carries a video set (VPS) or sequence set (SPS) that differs from the next clip's header, the next clip is at risk unless all of its keyframes state every kind of setup unit. Picture sets are still judged place by place.
**Rules out:** judging HEVC video and sequence sets place by place; further repair cases for unusual setup data.
**Implemented in:** `parts_at_risk` in `src/engine/remux_helper.py`; `tests/test_join_setup_carry.py`.
**Supersedes:** D-643, in part: its way of comparing HEVC video and sequence sets.
**Related:** D-642, D-643.
**Issue:** #811
