# D-631 · A surround mark is written only when the whole output track qualifies

**Date:** 2026-12-31
**Status:** in force

**Question:** In a join, sometimes only some clips are folded down from surround while the rest of the track is ordinary stereo. Should the file still carry the Dolby Surround mark?
**Answer:** the owner: "Only if all of it (Recommended)". The mark is written only when the whole output track is surround-mixed. The folded clips still get the surround mix.
**Rules out:** marking only the folded clips' own stretches.
**Supersedes:** nothing.
**Where:** `join_mark_whole_tracks` and `join_true_marks` in `src/engine/remux_helper.py`; tests `tests/test_downmix_join.py`; plan `docs/plans/downmix-surround.md`. Not yet reviewed.
**Related:** D-630, D-016.
**Issue:** #793
