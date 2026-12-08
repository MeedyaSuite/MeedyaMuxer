# D-288 · The 3D whole-copy code lives in `two_view_copy.py`, and only MKV sources with a frame-packed layout are refused into MOV

**Date:** 2026-12-08
**Status:** in force

**Question:** Two points in D-287 no longer match what was built and measured: where the code is, and which frame-packed layouts are refused into MOV. What stands?
**Answer:** applied from the owner's principles (keep what works and has been verified; refuse only what really breaks; never leave the record saying something untrue), not asked. (1) The put-back, the check and the track-name code are in `src/two_view_copy.py`, with routing in `src/remux_helper.py` and `src/video_preservation.py`; D-287 named `src/mv_hevc_3d.py` (that file was part of an unfinished attempt and does not exist). (2) D-287 item 7 said frame-packed layouts into MOV are refused. Measured on 8 December 2026: an MP4 carrying a left-eye-first side-by-side or top-and-bottom layout (`st3d`) goes into MOV, keeps its layout boxes and passes the box check, so that route stays open. Only an MKV source with such a layout into MOV is refused, with the reason, because that route has no written and checked layout box; right-eye-first layouts and layouts MP4 cannot state stay refused into MP4 and MOV. (3) The check that proves a two-view copy fails closed: a source that holds a second-view box but whose tracks cannot be listed is refused with "Nothing was saved", never passed unchecked. Everything else in D-287 stands.
**Rules out:** refusing a measured, working MP4-to-MOV layout route; a 3D check that passes when it could not look.
**Where:** `src/two_view_copy.py` (`verify_two_view_copy`), `src/remux_helper.py`, `tests/test_refusals_3d.py`, `tests/test_two_view_copy.py`; found by the Opus review of build 75 work.
**Supersedes:** none.
**Superseded in part by:** none. Refines [D-287](287-3d-two-view-video-to-mp4-and-mov-is-copied-whole-by-macos-with-its-descriptions-and-track-names-put-back-and-checked.md).

**Issue:** [#445](https://github.com/MeedyaSuite/MacRemuxHelper/issues/445)
