# D-060 · MP4 and MOV joins hold the earlier picture instead of cutting sound

**Date:** 2026-12-01
**Status:** in force

**Question:** how does an MP4 or MOV join keep sound in step without re-encoding it, now that the earlier edit lists were measured out of step in FFmpeg-based players (review R2, exact-starts E17)?
**Answer:** applied from D-038 and the owner's standing principles, not asked (run plan section 2, items 1, 2 and 2a). Sound is never cut at a join: each sound track plays as one run, each section's pictures start where its own sound plays, and the earlier section's last picture is held meanwhile, at most a tenth of a second. The video's decode times are rebuilt so that every video edit has the same decode delay. AAC, AC-3, E-AC-3, PCM, MP3 and the other fixed-frame codecs the design names (MP2, DTS) are accepted in joins of two or more sections; other codecs stop the join. An AAC track that runs longer than the pictures gets one edit for each section and a notice; any other such track stops the join. A join whose check fails publishes nothing; no plain export of a join is published. A single clip keeps its earlier path. H.264 video with B-frames starts at the keyframe in MP4 and MOV until a person has watched hidden lead-in joins in QuickTime Player.
**Rules out:** cutting or re-encoding sound to remove drift; publishing the plain export of a join that is out of step; judging a join by a half-picture drift rule, for AC-3 or anything else; an empty edit inside a sound track; publishing an MP4 or MOV join that fails a check of its written file.
**Where:** `src/mp4_edits.py` (`section_starts`, `decode_delay_tables`, `sound_layout`, checks in `verify_join_edits`); `lay_out_join`, `check_join_sound`, `can_line_up` and `line_up_single_section` in `src/remux_helper.py`; notice K in `src/exact_starts.py`; design `docs/plans/exact-starts.md` 4.12. Not built: the bundled Apple check (4.12 check 5, package P11b) and the keyframe retry for a failed lead-in (package P08), both #138. Open: #135, #136, #137, #139, #140. The owner may overturn the hold (the alternative is in exact-starts section 3, point 6).
**Supersedes:** D-055.
**Superseded in part by:** [D-496](496-mp4-and-mov-joins-whose-sound-cannot-line-up-exactly-are-allowed-within-a-drift-limit-set-in-settings.md)

**Issue:** [#45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45)
