# D-579 · The MP4 and MOV sound-hole check looks at the part of a trimmed clip that the cut copy holds, and every hole is carried

**Date:** 2026-12-27
**Status:** in force

**Question:** The MP4 and MOV hole check (D-564) read the whole original of a trimmed clip, so a hole outside the kept part refused a join that works (a clean MOV with a clip whose sound has a gap at 1.05 s, trimmed 2.5 to 4 s, 0 to 0.5 s or 0 to 1.0 s: refused by the check and the job, made with the check off); and a start just after the gap really fails in the job with an unclear timing error. Only the first hole of a track was carried back, so an early hole outside the kept part could hide a later one inside it.
**Answer:** Applied from the owner's rule that the check and the job must not disagree (D-564, D-566). For a trimmed clip the check and the job count a hole when it ends after the cut copy starts (the keyframe the start moves back to) and no later than the kept part's end: a hole the kept part ends inside is not counted, a hole the copy starts inside or that lies between the keyframe and the chosen start is. A clip used whole is checked whole. Every hole of a track is carried in soundHoleFacts (a list of start, end and length), and the kept part is applied each time it is used. The file is still read once for all its tracks.
**Rules out:** looking at the whole original of a trimmed clip; carrying only the first hole; an unclear timing error for a hole the check can see.
**Where:** `check_join_sound_holes`, `packet_all_sound_holes`, `previous_keyframe_time`, `sound_holes_in_kept_part`, `join_blockers`, `build_join`'s caller in `run_join_job` in `src/engine/remux_helper.py`; `tests/test_join_sound_hole_kept_section.py`, `tests/test_join_sound_hole_check.py`. Sound that is PCM is still checked whole (not narrowed).
**Refines:** D-564.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#731](https://github.com/MeedyaSuite/MeedyaMuxer/issues/731)
