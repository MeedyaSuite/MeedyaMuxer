# D-592 · PCM 5.1(side) and 5.0(side) agree with unstated PCM of the same size, because a Matroska file states neither name

**Date:** 2026-12-28
**Status:** in force

**Question:** D-586 refused 5.1(side) and 5.0(side) PCM against unstated PCM, so 14 joins into MKV that worked before (paired MOV PCM with AC-3, FLAC or MKV PCM, and a copied second PCM track beside a converted first one) were offered and then refused with 'channel layout (5.1(side) → None)'. Should they agree?
**Answer:** Yes. `join_signatures_agree` lets unstated PCM of 5, 6 or 8 channels agree with any layout of the row players get right for that count (5.0 and 5.0(side), 5.1 and 5.1(side), 7.1): the speakers are the same for a player and a Matroska file cannot state either name. 7.1(wide), 3 and 4 channel layouts and every other layout still do not agree. The 14 joins are made again.
**Rules out:** refusing, after offering, a join that was made before; treating 5.1(side) as different speakers from 5.1 for a player.
**Where:** `join_signatures_agree` in `src/engine/remux_helper.py`; `SideNamedPcmJoinsIntoMkvTests` and `test_signature_leniency_only_for_guessed_layouts` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** D-586 (unstated against the (side) names).
**Supersedes:** none.

**Issue:** [#736](https://github.com/MeedyaSuite/MeedyaMuxer/issues/736), [#737](https://github.com/MeedyaSuite/MeedyaMuxer/issues/737)
