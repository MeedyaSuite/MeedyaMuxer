# D-103 · Limited-range motion JPEG in MKV is refused for MOV

**Date:** 2026-12-02
**Status:** in force

**Question:** A motion JPEG video track stated as limited range (black at 16, white at 235) in MKV: what should happen when it goes into MOV? (#195 item 8, #175)
**Answer:** applied from the owner's principles ("never publish a wrong file"), not asked. Measured with FFmpeg 9.0.2: MOV's colour box has no range, and a reader takes motion JPEG with no stated range as full range, so the picture would be shown with wrong blacks and whites. FFmpeg cannot say limited range there, so the remux is refused with the reason and the advice to choose MKV. MP4 and full-range motion JPEG are unchanged. A join into MOV is not covered yet (see the tracker).
**Rules out:** saving such a track to MOV without saying so.
**Where:** `refuse_limited_range_mjpeg_for_mov` in `src/remux_helper.py`; `tests/test_tidy_195.py`.
**Supersedes:** nothing.

**Issue:** [#195](https://github.com/MeedyaSuite/MacRemuxHelper/issues/195)

**Superseded in part by:** D-112
