# D-112 · Register corrections: D-105's issue is #213, D-104 narrows D-072, and D-103 covers MOV output from any source

**Date:** 2026-12-02
**Status:** in force

**Question:** The independent review of D-102 to D-108 found three records whose words do not match the code or the tracker. Records are never edited, so how are they corrected? (#218 items 5 and 6)
**Answer:** by this record, with a "Superseded in part by" note on the old files. (1) D-105 names no issue; its issue is #213. (2) D-104 point 3 (in a shape join an HEVC section never starts on re-compressed pictures) narrows D-072 (HEVC starts are re-compressed first) for shape joins only; D-072 stands everywhere else. (3) D-103's title says the picture is "in MKV", but the code (`refuse_limited_range_mjpeg_for_mov`) refuses limited-range motion JPEG from any source going to MOV; MP4 output is allowed. The code is right: MOV's colour box cannot state a range, whatever the source container is.
**Rules out:** reading D-105 as having no issue; applying D-072's re-compression to a shape join; reading D-103 as covering only MKV sources.
**Where:** `no_recompressed_hevc_start_across_shapes` and `refuse_limited_range_mjpeg_for_mov` in `src/remux_helper.py`.
**Supersedes:** D-072 in part (for shape joins), D-103 in part (its title).

**Issue:** [#218](https://github.com/MeedyaSuite/MacRemuxHelper/issues/218)
