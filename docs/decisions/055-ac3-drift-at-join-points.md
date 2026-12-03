# D-055 · Sound at join points in MP4 and MOV, AC-3 measured

**Date:** 2026-12-01
**Status:** superseded by D-060

**Question:** how does an MP4 or MOV join keep sound in step without re-encoding it, and how is AC-3 sound, which is not edited, judged?
**Answer:** applied from D-038 and the owner's standing principles, not asked. D-054's answer stands: AAC sound gets one edit per section, starting on whole sound packets with no empty edit inside a track; other sound is not edited, and the plain export is saved only when its measured drift is at most half a picture; setup data and copied messages added by joining are removed at export. AC-3 is now measured, as packets of 1536 samples counted as one run, after checking that every packet holds exactly that. Because Apple's frameworks play AC-3 256 samples earlier than FFmpeg does, an AC-3 join of two or more sections is saved only when the drift is within half a picture both with and without that shift, with 1 ms to spare.
**Rules out:** re-encoding or cutting sound to remove drift; an empty edit inside a sound track; judging a join by stored sample durations, which stretch over the gaps; publishing an MP4 or MOV whose sound plays half a picture or more out of step in either reading, or whose drift cannot be measured.
**Where:** `src/mp4_edits.py` (`plain_export_lags`, `farthest_played`), `line_up_join_sound`, `keep_plain_export`, `plain_join_measure` and `ac3_frame_length` in `src/remux_helper.py`; design `docs/plans/exact-starts.md` 4.10.2 to 4.10.5. E-AC-3, MP2, MP3, DTS, PCM and other sound with two or more sections is still refused. Open: #115, #116, #122, #123.
**Supersedes:** D-054.

**Issue:** [#121](https://github.com/MeedyaSuite/MacRemuxHelper/issues/121)

**Superseded by:** D-060
