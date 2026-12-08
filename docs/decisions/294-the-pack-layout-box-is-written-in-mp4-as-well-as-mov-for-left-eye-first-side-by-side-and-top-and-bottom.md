# D-294 · The `pack` layout box is written in MP4 as well as MOV for left-eye-first side by side and top and bottom

**Date:** 2026-12-08
**Status:** in force

**Question:** D-290 made the app write the box that macOS reads for a frame-packed 3D layout (both eyes in one picture) in a MOV only. Should an MP4 with the same layout get the same box?
**Answer:** applied from the owner's principles (keep what works and has been verified; the same kind of file should be treated the same way), not asked. Yes. The `pack` box (inside `vexu`, after `eyes`) is the same in the two containers, so `choice_boxes` no longer takes a MOV flag: a left-eye-first side by side or top and bottom choice always writes `st3d` and `vexu` holding `eyes` and `pack`, in MP4 and MOV, in the save route, in a Stereoscopic choice on an MP4 or MOV source, and in a join. The save route writes it for MKV sources into MP4 as well as MOV, and the check after the copy requires it in both (refusal "lost its MP4 stereo layout box", nothing saved). A file with only `st3d` copied as it was is still kept as it was; it does not gain the box. Joins into MOV stay refused (D-290).
**Rules out:** an MP4 shown flat by macOS when its layout was known; saving an MP4 whose layout box was not read back; adding the box to an MP4 or MOV that is copied unchanged.
**Where:** `choice_boxes`, `boxes_after_choice`, `set_mp4_layout` in `src/video_preservation.py`; the save route and `verify_video_signals` in `src/remux_helper.py`; `tests/test_frame_packed_mp4.py`, `tests/test_stereoscopic_choice.py`; `docs/USER_GUIDE.md` (3D paragraph).
**Supersedes:** none.
**Refines:** [D-290](290-an-mkv-with-a-left-eye-first-side-by-side-or-top-and-bottom-layout-may-be-saved-as-mov-with-a-pack-box-that-is-written-and-read-back.md).

**Issue:** [#471](https://github.com/MeedyaSuite/MacRemuxHelper/issues/471)
