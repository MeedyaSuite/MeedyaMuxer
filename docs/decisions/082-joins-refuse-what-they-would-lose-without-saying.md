# D-082 · Joins refuse what they would lose without saying

**Date:** 2026-12-01
**Status:** in force

**Question:** what should a join do with clips that are placed differently in the frame, or that hold two views of the picture (Apple spatial video, one view for each eye) (#74 points 1 and 3, #60)?
**Answer:** applied from the owner's keep-safe principle (when unsure, change nothing) and D-043, not asked: the join stops before anything is written and says which clip differs. A joined file holds one placement, so two placements would leave one clip wrong. FFmpeg, which does the copying, keeps only the first view, so a join of spatial video would show one eye only. Dolby Vision's sample names (`dvh1`, `dva1`) are not a second view. Side-by-side stereo and spherical video were measured and already behave safely (kept in MKV; side-by-side kept in MP4; the rest refused with a reason), so nothing was added for them.
**Rules out:** joining such clips under one clip's setting, and a join that drops a view without saying.
**Where:** `refuse_mixed_placement`, `video_placement` and `has_second_view` in `src/remux_helper.py` (called from `read_join_inputs`); tests `tests/test_lesser_findings.py`, `tests/test_spatial_joins.py`.
**Supersedes:** nothing.

**Issue:** [#74](https://github.com/MeedyaSuite/MacRemuxHelper/issues/74)
