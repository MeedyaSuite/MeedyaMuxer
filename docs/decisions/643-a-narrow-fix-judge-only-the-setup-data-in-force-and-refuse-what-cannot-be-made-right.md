# D-643 · A narrow fix: judge only the setup data in force, and refuse what cannot be made right

**Date:** 2027-01-01
**Status:** superseded in part by D-646

**Question:** The third and last review of D-642 did not pass (#811): some joins that were right before were refused, and in one rarer case a join with wrong pictures was reported as good. How should this go on?
**Answer:** The owner chose the narrow fix. Only what is still in force when a clip ends counts, by the kind of setup unit and, for a picture set, its number, compared with what the next clip's header states there. Where a clip is at risk and a prepared copy would not clear it, the join is refused. The other awkward clips (some MP4 clips with text subtitles, some open-GOP clips, a clip whose last keyframe states only its own change) stay refused, with one plain message naming the clip. One build and one check of this fix only.
**Rules out:** more repair cases for unusual setup data; joining a clip that is still at risk after preparation.
**Implemented in:** `parts_at_risk`, `refuse_if_copy_changes_pictures`, `SetupUnsafe`, `stage_for_append` and `build_join` in `src/engine/remux_helper.py`; `tests/test_join_setup_carry.py`.
**Supersedes:** D-642, in part: its way of comparing what earlier clips carry.
**Related:** D-641, D-642.
**Issue:** #811, #808
