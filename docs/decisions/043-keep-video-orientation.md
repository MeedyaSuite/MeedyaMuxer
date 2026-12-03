# D-043 · Video orientation is kept in every processed file

**Date:** 2026-12-01
**Status:** in force

**Question:** what happens to a video's rotation and mirroring settings when it is remuxed, joined or otherwise processed?
**Answer:** the owner requires them to be retained.
**Rules out:** dropping or changing them, and joining clips with different settings into one file under only one of them.
**Where:** `src/remux_helper.py` (`video_orientation`, `join_track_signature`, `check_native_video_compatibility`), `src/video_preservation.py` (`only_orientation`), `src/recording_details.py` (`_set_matrix`).
**Supersedes:** nothing.

**Issue:** [#69](https://github.com/MeedyaSuite/MacRemuxHelper/issues/69)
