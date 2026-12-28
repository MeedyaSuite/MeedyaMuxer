# D-489 · PCM and FLAC stay allowed for labelled tracks, and the labels they cannot keep are listed as losses

**Date:** 2026-12-20
**Status:** in force

**Question:** PCM (plain uncompressed sound) cannot carry small labels some tracks have: a dialogue level (how loud speech is meant to play), a Dolby Surround mark (says surround is folded into two channels), or downmix levels (how 5.1 folds to stereo). Read literally, D-486 would refuse PCM for any track with such a label, which joins have always done silently. What should happen for those tracks?
**Answer:** Allow PCM, list the lost labels. PCM keeps the sound exactly, so it stays allowed. For a track that has such labels, the join box lists each one as a loss the person must agree to, so nothing is lost silently. Spatial or object sound (Atmos, DTS:X, DTS-UHD, IAMF, Auro) is still refused for every target, PCM included.
**Rules out:** dropping labels without saying so; refusing PCM because a track has labels.
**Where:** `join_target_gate` in `src/engine/audio_reencode.py` (labels a PCM or FLAC target cannot carry go to `losses`, not `reasons`); tests `tests/test_join_target_gate.py`; plan `docs/plans/join-audio-match.md`. FLAC is treated like PCM (also uncompressed-equivalent, cannot hold the labels); this is the builder's reading of the answer, not a separate owner answer.
**Supersedes:** nothing. It refines the earlier decision on unique features for the uncompressed targets: labels they cannot hold are listed losses, not refusals.
**Related:** D-044, D-113, D-485, D-486, D-488.
**Superseded in part by:** [D-490](490-auro-3d-in-a-join-stays-an-exact-copy-or-same-rate-24-bit-pcm-from-a-lossless-source-and-flac-is-refused.md)

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
