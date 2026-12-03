# D-053 · Sound at join points in MP4 and MOV

**Date:** 2026-12-01
**Status:** in force

**Question:** how does an MP4 or MOV join keep sound in step without re-encoding it, and what happens when that cannot be done?
**Answer:** applied from D-038 and the owner's standing principles, not asked. Every MP4 or MOV join gets the sound's true sample durations and one edit per section on video and sound. If the edits cannot be written and checked, the plain export is saved only when its sound would end less than half a picture out of step, and the log says so; otherwise nothing is saved and MKV is suggested. Setup data that joining itself added to HEVC keyframes is removed again at export. The join check says that players other than Apple's may run the sound late.
**Rules out:** re-encoding or cutting sound to remove drift, and publishing an MP4 or MOV whose sound is half a picture or more out of step.
**Where:** `src/mp4_edits.py` and `line_up_join_sound` in `src/remux_helper.py`; design `docs/plans/exact-starts.md` 4.10.5; open points #111, #112 and #113.
**Supersedes:** nothing.

**Issue:** [#45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45)

**Superseded by:** D-054
