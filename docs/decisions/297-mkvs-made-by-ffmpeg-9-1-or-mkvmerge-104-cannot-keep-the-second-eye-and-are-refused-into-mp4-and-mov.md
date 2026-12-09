# D-297 · MKVs made by FFmpeg 9.1 or mkvmerge 104 cannot keep the second eye, and are refused into MP4 and MOV

**Date:** 2026-12-08
**Status:** in force

**Question:** An MKV made from Apple two-view video (MV-HEVC) by FFmpeg 9.1 or mkvmerge 104 still says "two views" in its header. Can the app make a working MP4 or MOV from it?
**Answer:** applied from the owner's principles (never lose the only good copy; never write from guesses; say what is true), not asked. No. Measured on 8 December 2026: mkvmerge 104 throws the second eye away completely (the header still says two views, and the file holds no second-eye pictures). FFmpeg 9.1 keeps both eyes' pictures but leaves out the second eye's settings (they lived only in Apple's `lhvC` record), so the second eye cannot be decoded. A copy of such an MKV into MP4 or MOV by FFmpeg or MP4Box writes the first eye's settings only; macOS then shows the left eye to both eyes while `tools/stereocheck.swift` and ffprobe still pass. So the app classifies the MKV from its first seconds (one eye only; both eyes' pictures without the settings; both with the settings; or could not be checked) and refuses MKV into MP4 or MOV, each reason ending "Nothing was saved." The Queue shows the same truth. The settings are never rebuilt from guesses. The full writer for an MKV that really holds a decodable second eye with its settings waits until a real such file exists; until then that case says "not supported yet (#480)".
**Rules out:** writing `lhvC` or `vexu` boxes from guesses (D-290, D-288); trusting a check that passes while macOS shows fake 3D; telling an MKV source to "Use MKV" as if it were a fix.
**Where:** `classify_second_view`, `read_stored_samples` in `src/video_preservation.py`; `mkv_second_view`, `mkv_second_view_reason`, `stereo_state` in `src/remux_helper.py`; `tests/test_b78c_second_view_setup.py`; `docs/USER_GUIDE.md` (3D and two-view video).
**Supersedes:** none.
**Refines:** [D-296](296-mkv-can-hold-two-views-and-the-refusal-of-mv-hevc-into-mkv-stays-for-the-details-it-would-lose.md) and [D-280](280-3d-4k-support-keeps-stereoscopic-video-on-mp4-and-mov-detects-and-tags-it-and-converts-nothing-for-now.md) (what happens to an MKV that lists two views).

**Issue:** [#480](https://github.com/MeedyaSuite/MacRemuxHelper/issues/480)
