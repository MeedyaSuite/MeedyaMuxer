# D-572 · A converted clip is given the dialogue level only when the matched clip is the longest input, and the agreement text says so

**Date:** 2026-12-27
**Status:** in force

**Question:** D-567 said a converted clip carries the dialogue level of the longest input file (the film). The code gave the number of whichever clip was matched, so matching a 35 s trailer at -27 would mark a 5000 s film -27; and the agreement text for the normal case read 'Not kept. Only the original keeps it. [Cannot be recovered]'.
**Answer:** Applied from the owner's answer of 27 December 2026 (keep the number from the longest input file; none stated means play as it is). The rule applies only where the matched clip is the longest input by the length each clip keeps (a tie counts as longest; a clip of unknown length does not). Where a longer clip exists the previous refusal stays. The agreement item for a clip given the film's level now says the clip is given the matched file's value (the longest input file), that a film with none adds nothing and the sound plays as it is, and is not marked unrecoverable (new kind sound-label-given).
**Rules out:** giving a trailer's dialogue level to a longer film; wording that says a label is lost when nothing of the clip's is lost.
**Where:** `join_matched_is_longest`, `join_gate` and `compare_join_clip` (`matched_longest`), `check_join_clips`, `plan_join_tracks`, `build_join` in `src/engine/remux_helper.py`; kind `sound-label-given` in `src/engine/loss_items.py`; `tests/test_join_given_dialogue_level.py`.
**Refines:** D-567.
**Supersedes:** none.

**Refined by:** [D-578](578-the-check-and-the-job-measure-each-clip-by-the-section-the-person-chose-worked-out-once-from-the-originals.md) (the check and the job measure each clip by the section the person chose, worked out once from the originals).
**Refined by:** [D-581](581-the-note-under-a-join-option-says-label-given-when-the-converted-clip-is-given-the-dialogue-level-not-labels-not-kept.md) (the note under a join option says a label is given when the converted clip is given the dialogue level, not that labels are not kept).

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
