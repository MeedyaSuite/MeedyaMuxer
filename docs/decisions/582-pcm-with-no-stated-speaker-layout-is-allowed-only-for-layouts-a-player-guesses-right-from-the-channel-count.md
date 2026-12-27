# D-582 · PCM with no stated speaker layout is allowed only for layouts a player guesses right from the channel count

**Date:** 2026-12-27
**Status:** in force

**Question:** D-580 let a PCM track with no stated speaker layout through whenever its channel count matched. A Matroska file cannot record which speaker each PCM channel is, so a player guesses from the count. That is right for 5.0, 5.1 and ordinary 7.1, but wrong for others: for example three channels (left, right, centre) are read as 2.1, so the centre (the dialogue) is silent in stereo. Quad (side), 3.1 and 3.0 (back) are wrong the same way, and 7.1 (wide) is labelled ordinary 7.1.
**Answer:** Applied from the owner's rule that the safe choice is the default and that nothing is changed silently. The unstated PCM layout is accepted only when the approved layout is one a player guesses correctly: 5.0 or 5.0(side) for 5 channels, 5.1 or 5.1(side) for 6, 7.1 for 8 (mono and stereo are unchanged). Any other layout is refused with the plain speaker-layout refusal. The early check no longer offers PCM for those layouts in an MKV working copy and says to choose FLAC, which keeps them.
**Rules out:** accepting any unstated PCM layout because the channel count matches; guessing the layout for the person.
**Where:** `join_target_layout_is_guessed_right` and the speaker-layout guard in `convert_join_audio`, and the early check in `plan_lossless_audio`, in `src/engine/remux_helper.py`; `tests/test_join_pcm_speaker_layout.py`.
**Refines:** [D-580](580-pcm-sound-in-a-matroska-working-copy-is-judged-by-its-channel-count-when-the-copy-cannot-state-the-speaker-layout.md).
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727)

Refined by [D-583](583-pcm-is-allowed-for-every-named-speaker-layout-in-mp4-and-mov-because-those-files-state-the-layout-matroska-stays-as-in-d-582.md)
