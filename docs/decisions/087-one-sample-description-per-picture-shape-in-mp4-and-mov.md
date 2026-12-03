# D-087 · MP4 and MOV keep a change of picture shape as one sample description per shape, after Apple's reader was measured

**Date:** 2026-12-02
**Status:** in force

**Question:** how should an MP4 or MOV copy of a recording that changes picture shape (4:3 to 16:9 inside one stream) hold the change, when D-049 says "kept in the video data so that compatible players follow it" and the plan said "write no `pasp` box" for H.264 and HEVC? (#95, #70, #23.)
**Answer:** applied from D-049 and the owner's principle "never publish a wrong file", after a measured fact, not asked. Apple's own reader (AVFoundation) was tested on generated files on 2 December 2026. A change inside the video data alone is not followed for MPEG-2 (no change reported, with or without the pixel-shape box), and for H.264 and HEVC it stops decoding at the change (error -12137), so "write no `pasp`" would give files Apple cannot play to the end. One sample description for each shape (each with its own setup data and `pasp`) is followed by Apple for MPEG-2, H.264 and HEVC in MP4 and MOV: the description changes at the switch and every picture decodes. So MP4 and MOV get one sample description per shape; the pictures are not touched. MKV declares one shape, chosen by the setting of D-049 (longest-running by default), and the log names where the other shape is shown. If a change cannot be written in MP4 or MOV, nothing is saved and MKV is suggested.
**Rules out:** writing no `pasp` and leaving an in-stream change for MP4 or MOV; GPAC's `avc3` form (Apple cannot decode it); silently showing one shape for a recording that changes.
**Where:** `src/picture_shapes.py`, `keep_picture_shapes` in `src/remux_helper.py`; `tests/test_picture_shapes.py`; the checker `tools/shapecheck.swift`.
**Supersedes:** nothing.

**Issue:** [#95](https://github.com/MeedyaSuite/MacRemuxHelper/issues/95), [#70](https://github.com/MeedyaSuite/MacRemuxHelper/issues/70)
