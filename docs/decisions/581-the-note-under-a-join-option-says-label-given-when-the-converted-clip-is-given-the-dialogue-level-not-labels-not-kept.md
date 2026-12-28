# D-581 · The note under a join option says a label is given when the converted clip is given the dialogue level, not that labels are not kept

**Date:** 2026-12-27
**Status:** in force

**Question:** The note under an option still read 'Labels not kept, for the shorter clips only ... dialogue level -24 dB is added', which contradicts the agreement wording of D-572 (the clip is given the film's number, nothing of its own is lost).
**Answer:** Applied from the plain-English rule and D-572. When the only labels listed are ones the clip is given, the note reads 'Label given to the converted clips (listed to agree to): ...'; a label that is really lost keeps the older 'Labels not kept' wording. A comment in `src/engine/loss_items.py` that named D-573 for the sound label now names D-572, and the D-573 row of the decisions index is moved into number order (index row only).
**Rules out:** telling the person a label is not kept when one is given.
**Where:** `join_label_loss_note` in `src/engine/remux_helper.py`; `tests/test_join_given_dialogue_level.py`.
**Refines:** D-572.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#731](https://github.com/MeedyaSuite/MeedyaMuxer/issues/731)
