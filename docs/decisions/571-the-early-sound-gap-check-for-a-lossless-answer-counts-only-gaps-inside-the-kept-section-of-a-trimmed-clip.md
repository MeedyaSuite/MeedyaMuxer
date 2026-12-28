# D-571 · The early sound gap check for a lossless answer counts only gaps inside the kept section of a trimmed clip

**Date:** 2026-12-27
**Status:** in force

**Question:** The early check for PCM, FLAC or ALAC read the whole original file for gaps in the sound, but the job reads the trimmed copy, so a join that works was refused early; and the early check picked the longest clip by its whole length, not its trimmed length.
**Answer:** Applied from the owner's rule that the early check and the job must not disagree (D-566). For a trimmed clip the early check looks at the sound packets of the original and refuses only when a gap overlaps the kept section; a gap before the start is not counted (the cut may move back to a keyframe and take it in, which the job then refuses), a gap after the end is not counted, and sound that is not in fixed frames is left to the job. A clip used whole is read whole, as before. The longest clip (the pattern) is chosen by the trimmed length, as the job does.
**Rules out:** an early refusal for a gap that the kept section does not hold; judging the longest clip by its whole length when it is trimmed. A gap just before the start may still be refused later by the job.
**Where:** `join_lossless_gap_line`, `plan_lossless_audio` (`trims`), `join_lossless_blockers`, `join_kept_section`, `join_trim_window`, `sound_holes_in_packets` in `src/engine/remux_helper.py`; `tests/test_join_trimmed_gap.py`.
**Refines:** D-566.
**Supersedes:** none.

**Refined by:** [D-576](576-the-choices-and-the-per-track-menu-of-a-trimmed-clip-are-built-from-its-kept-section.md) (the choices and the per-track menu of a trimmed clip are built from its kept section).
**Refined by:** [D-577](577-a-sound-gap-counts-in-the-early-lossless-check-only-when-it-lies-wholly-inside-the-kept-section.md) (a sound gap counts in the early lossless check only when it lies wholly inside the kept section).

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
