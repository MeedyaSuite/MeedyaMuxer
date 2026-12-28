# D-576 · The choices and the per-track menu of a trimmed clip are built from its kept section

**Date:** 2026-12-27
**Status:** in force

**Question:** The early check for the whole join and the per-track menu planned the lossless answers from the whole original of a trimmed clip, so a clip whose only gap lay outside the kept part was offered nothing lossless (a 6 s PCM clip with a 4 s Dolby Digital clip with a gap at 1.05 s, trimmed 2.5 to 4 s, offered only the clip's own format).
**Answer:** Applied from the owner's rule that the early check and the job must not disagree (D-566, D-571). check_join_clips now passes the trims to the lossless planning, so a gap counts only inside the kept section for the whole-join choices and for every row of the per-track menu; a gap inside the kept part is still refused.
**Rules out:** building the choices from the whole original of a trimmed clip.
**Where:** `check_join_clips` in `src/engine/remux_helper.py`; `OptionsOfTrimmedClipTests` in `tests/test_join_trimmed_gap.py`.
**Refines:** D-571.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#731](https://github.com/MeedyaSuite/MeedyaMuxer/issues/731)
