# D-104 · Shape joins refuse clips of one shape with different setup data, check every picture decodes, and do not re-compress HEVC starts

**Date:** 2026-12-02
**Status:** in force; superseded in part by D-629

**Question:** The independent review R18 of D-101 found that clips of the same picture shape but different setup data share one description and the later clip cannot be decoded, and that an HEVC re-compressed start can make Apple show the next clip in the wrong shape. What should a shape join do? (#191)
**Answer:** applied from the owner's principle "when unsure, refuse". (1) Clips of one shape whose setup data differs are refused, in the join check and the join, with a plain reason. (2) A shape join's finished file must decode every picture in FFmpeg without errors, or nothing is published. (3) In a shape join an HEVC section never starts on re-compressed pictures; it takes its hidden lead-in or keyframe, and the Run Log says why, until a measurement shows Apple reads it correctly. (4) A clip whose shape is stated only by its file wrapper is refused early.
**Rules out:** one description for clips whose setup data differs; publishing a shape join that was not decoded end to end.
**Where:** `refuse_unequal_setup_in_a_shape`, `verify_every_picture_decodes`, `no_recompressed_hevc_start_across_shapes`, `refuse_container_only_shapes` in `src/remux_helper.py`; `tests/test_shape_joins_b6.py`.
**Supersedes:** nothing.

**Issue:** [#191](https://github.com/MeedyaSuite/MacRemuxHelper/issues/191)
