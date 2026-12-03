# D-107 · A MOV join of clips that state one detail in two places is refused, with the reason

**Date:** 2026-12-02
**Status:** in force

**Question:** Two MOV clips made with FFmpeg's `-metadata location=... -movflags use_metadata_tags` stopped a MOV join with "a second copy of location". Is that a fault to fix or a refusal to explain? (#209)
**Answer:** applied from the owner's principles ("when unsure change nothing"), not asked. Diagnosed: FFmpeg writes the tag both as a keyed `location` entry and as a user-data location, and a reader joins the two as one detail, so putting the source's keyed entry back repeats it. Camera and phone files use a different key name (for example the Apple location key), so they do not collide. Removing a box FFmpeg wrote would change a file beyond what the source held, so the join stays refused, now with a message saying why and what to choose (MKV, or make the clip again so the detail is stated once). Not tested on real camera files.
**Rules out:** deleting boxes from the output to make the check pass.
**Where:** the refusal in `src/remux_helper.py` (the `twice` check); `tests/test_tidy_195.py`.
**Supersedes:** nothing.

**Issue:** [#209](https://github.com/MeedyaSuite/MacRemuxHelper/issues/209)
