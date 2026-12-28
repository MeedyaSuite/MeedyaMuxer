# D-588 · A Mix between speakers that FFmpeg's surround filter cannot upmix gives a plain sentence and the choice is not offered

**Date:** 2026-12-27
**Status:** in force

**Question:** 'Mix' from 5.0 to 5.1(side) (and Dolby Digital 5.0 into MKV with Mix) failed with a raw FFmpeg error ('Error initializing filters') instead of a plain message, and the check had offered it. Should the check say it cannot be done?
**Answer:** Yes. `speaker_filter` raises 'Unsupported upmix <from> to <to>: FFmpeg cannot mix these speakers. Choose to keep the speakers as they are instead.' for the 53 pairs in `SURROUND_UNSUPPORTED_UPMIXES`; because `speaker_blocker` calls it, the choice disappears from the check and the job refuses in plain words. The list was built by trying every upmix pair on BOTH the Plus FFmpeg 9.1 and the LGPL FFmpeg 9.1 (the same 53 pairs failed on both), not from memory; a test re-runs every pair on both programs so the list cannot drift. Keeping the speakers (placing each one, the others silent) is not affected, and supported pairs (stereo to 5.1, 5.1 to 7.1 and the like) are still made.
**Rules out:** offering a Mix that FFmpeg cannot do; showing a raw FFmpeg error for it; building the list from memory.
**Where:** `SURROUND_UNSUPPORTED_UPMIXES` and `speaker_filter` in `src/engine/remux_helper.py`; `UnsupportedUpmixTests` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** none.
**Supersedes:** none.

**Issue:** [#740](https://github.com/MeedyaSuite/MeedyaMuxer/issues/740)
