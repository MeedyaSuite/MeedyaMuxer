# D-580 · PCM sound in a Matroska working copy is judged by its channel count when the copy cannot state the speaker layout

**Date:** 2026-12-27
**Status:** in force

**Question:** Joining DTS 5.1 and Dolby Digital 5.1 clips with PCM chosen was accepted by the check and then always failed in the job with 'the converted track does not have the approved speaker layout'; FLAC worked. It was reproduced with the app's own FFmpeg (9.1): the encoder is told the approved layout, but a Matroska file cannot store a layout for PCM, so it reads back as unknown.
**Answer:** Applied from the owner's rule that the check and the job must not disagree (D-566). The speaker-layout guard (which refuses a layout folded down) now skips PCM whose layout reads back as not stated: the channel count is still checked and must equal the approved one, so a fold-down is still refused. The finished MKV holds the PCM with its six channels and no stated layout, which is how Matroska holds PCM.
**Rules out:** refusing a join the helper can make because a file format cannot state a layout; weakening the channel-count check.
**Where:** The speaker-layout check in the conversion step of `src/engine/remux_helper.py` (message 'does not have the approved speaker layout'); `tests/test_join_pcm_speaker_layout.py`.
**Refines:** none.
**Supersedes:** none.
**Refined by:** [D-582](582-pcm-with-no-stated-speaker-layout-is-allowed-only-for-layouts-a-player-guesses-right-from-the-channel-count.md) (only layouts a player guesses right from the channel count).

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#731](https://github.com/MeedyaSuite/MeedyaMuxer/issues/731)
