# D-587 · Choices that always fail are not offered: PCM, FLAC and ALAC of the same size but different speakers, a matched PCM clip an MKV cannot label or that states no 3 or 4 channel layout; the PCM refusal names FLAC only where FLAC works

**Date:** 2026-12-27
**Status:** in force

**Question:** The check offered answers that the job then always refused: 3.0 against 2.1 or 3.0(back), and 7.1 against 7.1(wide), as FLAC or PCM; 'match' a clip whose PCM has 3 or 4 channels and states no layout; and, for an MKV, 'match' a clip whose PCM layout MKV cannot state. The PCM refusal also said 'Choose FLAC' where FLAC was refused too. Should these not be offered?
**Answer:** Not offered, each with a plain reason. (1) For PCM, FLAC and ALAC targets only (never Dolby or DTS), `speaker_blocker` refuses a track whose channel count equals the target's but whose speakers really differ (not 5.1 with 5.1(side), 5.0 with 5.0(side), quad with quad(side)). (2) `check_join_clips` does not offer 'match' when the matched PCM track states no layout at 3 or 4 channels, or when the output is MKV and the matched PCM's layout is one MKV cannot state (`join_match_pcm_reason`). (3) The PCM refusal for MKV says 'Choose FLAC to keep it' only when FLAC would be allowed, otherwise 'Choose MOV or MP4 as the output, which keep it'. Proven through the check and the job: everything offered is made, and 5.1 or 5.0 PCM with Dolby of the same speakers keeps every choice it had. Not reproduced and left: an unstated 24-bit 5.1 or 7.1 PCM film with FLAC offered and then refused (FLAC was made in every pair tried); an unstated 5.1 PCM clip matched to a clip that states 5.1(side) is still offered and then refused ('no match for track 2'), because unstated against 5.1(side) is refused as before (D-586).
**Rules out:** offering a choice the job always refuses; touching Dolby or DTS targets; advising FLAC where FLAC is refused.
**Where:** `speaker_blocker`, `join_match_pcm_reason`, `check_join_clips` and `plan_lossless_audio` in `src/engine/remux_helper.py`; `OfferedChoicesAreMadeTests` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** [D-582](582-pcm-with-no-stated-speaker-layout-is-allowed-only-for-layouts-a-player-guesses-right-from-the-channel-count.md).
**Supersedes:** none.

**Issue:** [#740](https://github.com/MeedyaSuite/MeedyaMuxer/issues/740), [#737](https://github.com/MeedyaSuite/MeedyaMuxer/issues/737)
