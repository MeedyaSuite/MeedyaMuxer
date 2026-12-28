# D-589 · A converted PCM track whose speaker layout was put back after a temporary copy is decoded with its real speakers, so no centre or surround goes silent

**Date:** 2026-12-28
**Status:** in force

**Question:** A trimmed or paired 3.0 or quad(side) MOV PCM track, converted to Dolby, PCM or a downmix, came out with its centre or surrounds at -120 dB (silent) with no warning. Why, and what is the fix?
**Answer:** D-585 puts the stated layout back only in the plan's own record; the temporary Matroska file states nothing, so FFmpeg guessed 2.1 for 3 channels and 4.0 for quad(side) and 3.1, and the plan's speaker names (centre, side) found nothing to move. The lossless check passed because both sides were decoded with the same wrong guess. `join_restore_pcm_layouts` now marks such a track (`restored_layout`) and `speaker_filter` begins its filter with `channelmap=channel_layout=<real layout>` for it (for Keep, Mix and an equal channel count), so the encoder and the comparison decode both see the real speakers. Measured per channel: 3.0 and quad(side), plain, trimmed and paired, into AC-3 and PCM 5.1(side) in MOV and MKV, all with every speaker at -17 dB and the others silent.
**Rules out:** converting a PCM track read with FFmpeg's guessed layout; a lossless check that compares a decode with itself.
**Where:** `join_restore_pcm_layouts` and `speaker_filter` in `src/engine/remux_helper.py`; `ConvertedPcmKeepsEverySpeakerTests` in `tests/test_join_pcm_speaker_layout.py` (level of each output channel).
**Refines:** D-585 (the label restored in the plan's record).
**Supersedes:** none.

**Issue:** [#740](https://github.com/MeedyaSuite/MeedyaMuxer/issues/740), [#741](https://github.com/MeedyaSuite/MeedyaMuxer/issues/741)
