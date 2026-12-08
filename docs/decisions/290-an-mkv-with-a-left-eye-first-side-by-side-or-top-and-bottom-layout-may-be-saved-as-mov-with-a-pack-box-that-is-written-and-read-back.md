# D-290 · An MKV with a left-eye-first side-by-side or top-and-bottom layout may be saved as MOV, with a `pack` box that is written and read back

**Date:** 2026-12-08
**Status:** in force

**Question:** D-288 item 2 refused an MKV with a frame-packed 3D layout (both eyes in one picture) into MOV, because no layout box was known to work there. Does a box exist that macOS reads?
**Answer:** applied from the owner's principles, measurement-backed (keep what works and has been verified; refuse only what really breaks; when the written result cannot be checked, refuse with a reason), not asked. Measured on 8 December 2026 on macOS (AVFoundation, FFprobe, FFmpeg): macOS reads the layout only from a `pack` box placed inside the video entry's `vexu` box after `eyes`, 24 bytes holding a `pkin` box with a version-and-flags word and then `side` (side by side) or `over` (top and bottom). Without the version-and-flags word macOS refuses the whole file. So when an MKV with StereoMode 1 or 3 (left eye first) is saved as MOV, the app writes `st3d` (right after the codec setup box, because FFmpeg's reader rejects it after `pasp`) and `vexu` with `eyes` then `pack`, then reads the boxes back and compares them; if they cannot be read back the job is refused ("lost its MP4 stereo layout box") and nothing is saved. A MOV with these boxes copied to MOV is kept byte for byte and saved to MKV gives StereoMode 1 or 3 again, because the plain-layout test now also accepts a `pack` box that agrees with `st3d`, and nothing else. Right-eye-first layouts and layouts MP4 cannot state stay refused. Joins into MOV stay refused with the old reason (the join route does not write the box). An MP4 with `st3d` saved as MOV is still copied as it was; it does not gain a `pack` box. Not measured: real HEVC input, a headset, right-eye-first layouts.
**Rules out:** refusing a layout macOS has been shown to read; saving a MOV whose layout box was not checked after writing; writing a left-first layout for a right-eye-first source.
**Where:** `src/video_preservation.py` (`add_frame_packing`, `frame_packing_box`, `plain_mp4_stereo_mode`), `src/remux_helper.py` (`stereo_layout_reason`, the save route, the check after the copy), `tools/stereocheck.swift` (prints `packing`), `tests/test_frame_packed_mov.py`, `tests/test_refusals_3d.py`; issues #445 and #462.
**Supersedes:** none.
**Refines:** [D-288](288-the-3d-code-lives-in-two-view-copy-and-only-mkv-sources-with-a-frame-packed-layout-are-refused-into-mov.md) (item 2).

**Issue:** [#462](https://github.com/MeedyaSuite/MacRemuxHelper/issues/462)
