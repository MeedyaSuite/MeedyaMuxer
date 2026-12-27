# D-586 · PCM tracks that name the same speakers differently agree in a join: unstated or stated 5.0, 5.1 and 7.1, and 5.1 with 5.1(side), 5.0 with 5.0(side); an exact match is taken first

**Date:** 2026-12-27
**Status:** in force

**Question:** A film with PCM 5.1 (layout stated, from a MOV) and a clip with Dolby Digital 5.1 (which FFmpeg names 5.1(side)) were offered PCM or 'match', then refused with 'no match for track 2 ... channel layout (5.1 -> None)'. The same happened for unstated 5.0 PCM against stated 5.0 MOV PCM. These are the same speakers in the same order under two names. Should the join accept them?
**Answer:** Yes, using the table of layouts a player gets right from the channel count (`PCM_GUESSED_RIGHT_LAYOUTS`): two PCM tracks agree when each side states no layout or both state layouts from the same row of the table for that channel count (5.1 with 5.1(side), 5.0 with 5.0(side)); a side that states nothing agrees only with the one layout a player picks for that count (5.0, 5.1 or 7.1). Never 7.1(wide), never 5.1(side) or 5.0(side) against unstated, never 3 or 4 channels. When a clip holds both a track that says the layout in the very words of the wanted one and a track that only agrees, the exact one is taken first. Proven with a PCM 5.1 film and a Dolby Digital 5.1 clip in both orders and with either one longer, to MOV and MP4.
**Rules out:** merging 7.1(wide) with 7.1; merging 3 and 4 channel layouts that differ; pairing a track that only agrees ahead of one that matches exactly.
**Where:** `PCM_UNSTATED_MEANS`, `join_signatures_agree` and `align_join_tracks` in `src/engine/remux_helper.py`; `test_signature_leniency_only_for_guessed_layouts`, `test_exact_match_is_preferred_when_aligning_tracks` and `PcmFilmMeetsDolbyClipTests` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** [D-583](583-pcm-is-allowed-for-every-named-speaker-layout-in-mp4-and-mov-because-those-files-state-the-layout-matroska-stays-as-in-d-582.md) (its re-check R1).
**Supersedes:** none.

**Issue:** [#736](https://github.com/MeedyaSuite/MeedyaMuxer/issues/736), [#737](https://github.com/MeedyaSuite/MeedyaMuxer/issues/737), [#740](https://github.com/MeedyaSuite/MeedyaMuxer/issues/740)
