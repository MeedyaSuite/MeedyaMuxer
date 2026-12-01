# D-075 · Sound at join points: nothing cut, nothing dropped, and how the earlier pieces fit together

**Date:** 2026-12-01
**Status:** in force

**Question:** what is the app's whole rule for sound where two sections meet in a join, and for the video setup data a join adds only to help MKVToolNix, now that several records cover parts of it?
**Answer:** applied from D-038 and D-044 and from run plan section 2 points 1 to 3, not asked. The parts that other records already hold are not restated: MP4 and MOV sound plays as one run and the earlier picture is held at each join (D-060, which replaced D-053, D-054 and D-055); a section's last picture may end early for short sound (D-064); several-stretch sound is copied but not joined (D-070); AC-3 and the other codecs (D-060, exact-starts 4.12). What this adds. (1) A join that cannot keep sound in step stops before anything is saved and suggests MKV (notice I); the plain export is never published as a substitute. (2) In an MKV join the start-up part of AAC sound (the "priming" the format marks to be skipped) is kept only for the first section. At each later join point the start-up sound plays while the earlier picture stays on screen, and the Run Log says how long. Before an AAC cut, enough extra sound packets are kept (one for later sections, more for the first and for MP4 and MOV) that no real sound is skipped. (3) Setup data that joining itself added to HEVC video only so that MKVToolNix could append it is taken out again when the file is written to MP4 or MOV, and so are the messages copied from it, but only when no source carried any of its own; where a source did, it is all kept and the Run Log says why (D-044: nothing a source carried is lost).
**Rules out:** cutting, padding or re-encoding sound to remove drift; publishing a join whose sound check failed; dropping setup data or messages that a source carried; leaving added setup data in an MP4 or MOV where no source had any.
**Where:** `scan_join_packets`, `verify_join_packets`, `plan_clip_trim`, `stage_for_append`, `add_inband_setup` and `lay_out_join` in `src/remux_helper.py`; `src/mp4_edits.py`; design `docs/plans/exact-starts.md` 4.10 and 4.12.
**Supersedes:** nothing.

**Issue:** [#45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45)
