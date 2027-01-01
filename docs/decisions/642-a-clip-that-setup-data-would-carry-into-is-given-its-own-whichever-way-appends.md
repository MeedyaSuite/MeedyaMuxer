# D-642 · A clip that setup data would carry into is given its own, whichever way appends

**Date:** 2027-01-01
**Status:** superseded in part by D-643

**Question:** D-641 judged the risk of broken pictures by where setup data sits. It refused joins that were harmless and let harmful ones through (a different setup stated at keyframes, H.264, and the MP4 export taking setup out again). How should the join protect the pictures?
**Answer:** Applied from the standing principles (never publish a broken file; do not stop what works), not asked: compare the setup data by content, for HEVC and H.264. A later clip whose header does not state what an earlier clip carries inside its video, and whose keyframes do not state their own, is first copied with its own setup data in every keyframe, and both ways of appending then use that copy. Setup data a clip held itself is never taken out on export. A clip whose own later keyframes rely on a change is not given a prepared copy, which would undo the change; the other way of appending is used, and where there is none the join says why and stops.
**Rules out:** judging the risk by position alone; refusing a join that can be made right; taking the packet check as proof of the pictures here.
**Implemented in:** `clip_setup`, `parts_at_risk`, `refuse_if_copy_changes_pictures`, `stage_for_append` and `build_join` in `src/engine/remux_helper.py`; `tests/test_join_setup_carry.py` (which decodes every picture).
**Supersedes:** D-641, in part: its answer for which ways such clips may take. Looking at every picture stands.
**Related:** D-101, D-638, D-640.
**Issue:** #808
