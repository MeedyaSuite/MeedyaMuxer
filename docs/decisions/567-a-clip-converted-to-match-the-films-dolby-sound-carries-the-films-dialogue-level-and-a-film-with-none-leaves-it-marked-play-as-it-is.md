# D-567 · A clip converted to match the film's Dolby sound carries the film's dialogue level; a film with none leaves it marked 'play as it is'

**Date:** 2026-12-27
**Status:** in force

**Question:** When a short clip's sound is converted to match the film's Dolby format, whose dialogue-level number (the number that tells the player how loud speech is, so the volume stays even) should the converted clip carry? Until now, a clip that stated no number was refused the film's format when the film stated one, so that format was not offered at all (checked with clips in AAC, MP2, PCM and Dolby Digital Plus sound).
**Answer:** The owner decided on 27 December 2026, in their words: "Keep the number from the longest input file (the film). IF no number is present, mark as 'play as it is'." In plain words: the converted clip carries the film's number. If the film states none, the converted track is marked "no dialogue level stated" (the ordinary -31, which players play as it is).
**Rules out:** the refusal "The file being matched states its own dialogue level, which this track does not state, and the converted track would be given it. This track is not converted." for this case, and the clip keeping its own number. Unchanged: a clip's own number that the film does not hold is still refused unless a shorter clip's person agrees (D-515); the loss list and Run Log still say which clips carry the film's number.
**Where:** `join_gate`, `join_is_given_dialogue_level` in `src/engine/remux_helper.py`; `tests/test_join_given_dialogue_level.py`.
**Refines:** D-512, D-513, D-515, D-516, D-113.
**Supersedes:** none.
**Refined by:** [D-572](572-a-converted-clip-is-given-the-dialogue-level-only-when-the-matched-clip-is-the-longest-input-and-the-agreement-text-says-so.md) (a converted clip is given the dialogue level only when the matched clip is the longest input, and the agreement text says so).

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725)
