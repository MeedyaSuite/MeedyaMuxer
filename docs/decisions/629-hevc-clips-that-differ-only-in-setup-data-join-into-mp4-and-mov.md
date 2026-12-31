# D-629 · HEVC clips that differ only in setup data join into MP4 and MOV, one description for each section

**Date:** 2026-12-31
**Status:** in force
**Question:** Same size, shape, profile and colour, but different setup data (another encoder, settings or frame rate): should a join still refuse? Settled from the brief on #791 and the owner's principles, not put to the owner and not the owner's own choice.
**Answer:**
1. MP4 and MOV keep one sample description for each section, so each is decoded with its own setup data. HEVC only.
2. Nothing is published unless FFmpeg decodes every picture, Apple's decoder (where the app has it) shows the same number, and inside each section every picture follows the one before it after the same time as in its own clip.
3. Clips that state different HDR mastering or light-level details are still refused: a section's own description keeps the first one's HDR boxes.
4. MKV still refuses: keeping the settings inside the video for MKV is not proven.
5. The time check of point 2 applies to joins across picture shapes too.
**Rules out:** one shared description for different setup data; publishing a file whose picture times were squeezed.
**Supersedes:** D-100 and D-104 in part (their refusal of different setup data, for HEVC into MP4 or MOV).
**Where:** `shape_only_differences`, `refuse_unequal_hdr_details`, `keep_section_shapes` and `check_section_times` in `src/engine/remux_helper.py`; `src/engine/picture_shapes.py`; `tests/test_mixed_rate_joins.py`.
**Issue:** #207, #791
