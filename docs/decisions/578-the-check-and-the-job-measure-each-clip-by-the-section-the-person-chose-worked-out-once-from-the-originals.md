# D-578 · The check and the job measure each clip by the section the person chose, worked out once from the originals

**Date:** 2026-12-27
**Status:** in force

**Question:** After D-572 the check compared the lengths of the sections the person chose, but the job compared the lengths of the cut copies. A start moved back to a keyframe can make the other clip's copy slightly longer than the matched one, so a join that the check offered failed in the job (a 4 s Dolby Digital clip at -24 with a 6 s PCM clip trimmed 1.5 to 5.3 s, matched to the first clip).
**Answer:** Applied from the owner's rule that the check and the job must not disagree (D-566, D-572). The helper works the length of each kept section out once, from the original clips and the trims (join_section_durations), carries it in the plan as sections, and the job uses it for whether the matched clip is the longest, which clips are shorter, and which clip is the pattern for lossless sound, in the whole-join and per-track answers.
**Rules out:** measuring the cut copies to decide whether a clip is the longest or shorter.
**Where:** `join_section_durations`, `build_join`, `plan_join_tracks`, `run_join_job` (plan `sections`) in `src/engine/remux_helper.py`; `tests/test_join_nearly_equal_lengths.py`.
**Refines:** D-572.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#731](https://github.com/MeedyaSuite/MeedyaMuxer/issues/731)
