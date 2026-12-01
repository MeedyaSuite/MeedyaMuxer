# D-054 · Aligned sound edits in MP4 and MOV joins

**Date:** 2026-12-01
**Status:** superseded by D-055

**Question:** how does an MP4 or MOV join keep sound in step without re-encoding it, now that the first method failed for several cases (E16)?
**Answer:** applied from D-038 and the owner's standing principles, not asked. When every sound track is AAC, each section gets one edit on video and sound; each later section's sound starts on a whole sound packet at or before its first picture, at most one sound frame early, and no sound track has an empty edit inside it. Other sound is not edited: the plain export is saved only when its measured drift is at most half a picture, otherwise nothing is saved and MKV is suggested. Setup data that joining added to HEVC keyframes is removed at export, and so are the messages (SEI) copied with it when no source packet carries any of its own; otherwise they stay and the log says why.
**Rules out:** re-encoding or cutting sound to remove drift; an empty edit inside a sound track; publishing an MP4 or MOV whose sound is half a picture or more out of step, or whose drift cannot be measured.
**Where:** `src/mp4_edits.py`, `line_up_join_sound` and `keep_plain_export` in `src/remux_helper.py`; design `docs/plans/exact-starts.md` 4.10.2 to 4.10.5. Drift can so far be measured only for AAC, because the design's rule for other sound gave wrong figures (#121), so a join of two or more sections with other sound is refused until that is settled. Open: #115, #116, #121, #122, #123.
**Supersedes:** D-053.

**Issue:** [#45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45)

**Superseded by:** D-055
