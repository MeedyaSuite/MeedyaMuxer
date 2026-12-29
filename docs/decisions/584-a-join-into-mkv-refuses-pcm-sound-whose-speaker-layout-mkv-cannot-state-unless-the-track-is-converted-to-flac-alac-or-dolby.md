# D-584 · A join into MKV refuses PCM sound whose speaker layout MKV cannot state, unless the track is converted to FLAC, ALAC or Dolby

**Date:** 2026-12-27
**Status:** in force

**Question:** Joining MOV clips with 3.0 or 7.1(wide) PCM into MKV was made with no warning and the speaker label was gone (a 3.0 film folded to stereo has its dialogue about 27 dB quieter). Should the join refuse it, as a plain remux already does?
**Answer:** Yes. The early check (Check Clips) and a backstop in the job (once conversions are planned) refuse a PCM track that would stay PCM in an MKV and whose layout MKV cannot state (the same test as a plain remux, `layout_would_be_lost`), and say plainly to choose MOV or MP4. A track that is converted to FLAC, ALAC or Dolby is not refused, so those choices still show. Layouts MKV reads back correctly (5.1, 5.1(side), 5.0, stereo) and PCM that states no layout are made as before. MOV and MP4 outputs are unchanged.
**Rules out:** making an MKV from PCM whose label would silently be lost; refusing a track that is converted to a lossless or Dolby format; changing the MKV setting follow-up (Microsoft form of PCM, default off).
**Where:** `join_mkv_pcm_label_lines`, `join_mkv_pcm_blockers`, `join_blockers` and `build_join` in `src/engine/remux_helper.py`; `MkvMustNotLoseAPcmLabelTests` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** [D-583](583-pcm-is-allowed-for-every-named-speaker-layout-in-mp4-and-mov-because-those-files-state-the-layout-matroska-stays-as-in-d-582.md).
**Supersedes:** none.
**Refined by:** [D-603](603-24-bit-32-bit-and-float-pcm-is-stored-as-alac-in-mp4-and-mov-and-flac-in-mkv.md)

**Issue:** [#741](https://github.com/MeedyaSuite/MeedyaMuxer/issues/741)
