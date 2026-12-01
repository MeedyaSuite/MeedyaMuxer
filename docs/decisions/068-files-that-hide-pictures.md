# D-068 · Files that hide pictures: kept hidden in MP4 and MOV, refused for MKV and joins until supported

**Date:** 2026-12-01
**Status:** in force

**Question:** what does the app do with a file whose edit list hides pictures (an exact start made by this app, or a trim in QuickTime Player, Photos or another app), until it can use such files everywhere?
**Answer:** applied from the owner's standing principles and D-044, not asked; the owner's own answer on exact starts is D-067. (1) Pictures a source hid are never shown: MKV and WebM output and joins refuse such a file, naming it, the reason and what to do instead, and never suggest a route that is wrong. (2) A remux into MP4 or MOV keeps them hidden: the tracks are copied unchanged and the source's own edit lists are written into the copy. Conversions and added tracks are refused where they cannot keep the pictures hidden: where the file plays more than one stretch, plays at another speed or is fragmented. A file with one stretch at normal speed is converted as before, because FFmpeg handles it correctly. (3) Every MP4 or MOV copy is checked for hidden pictures from its own written index, apart from FFmpeg's reading of it. (4) MKV stays refused for good for H.264 files that hide pictures, since no lossless H.264 that common players decode exists (exact-starts E10). (5) A file whose edit lists hide nothing is treated as before.
**Rules out:** writing a file that shows pictures its source hid; refusing a file whose edit list only starts or delays its tracks; refusing a conversion that gives a correct file today.
**Where:** `hidden_pictures`, `carry_edits` and `verify_carried` in `src/mp4_edits.py`; `remux`, `copy_plain`, `copy_spatial_movie`, `read_join_inputs`, `hidden_route` and `check_hidden_output` in `src/remux_helper.py`; design `docs/plans/hidden-pictures.md`.
**Supersedes:** nothing.

**Issue:** [#151](https://github.com/MeedyaSuite/MacRemuxHelper/issues/151)
