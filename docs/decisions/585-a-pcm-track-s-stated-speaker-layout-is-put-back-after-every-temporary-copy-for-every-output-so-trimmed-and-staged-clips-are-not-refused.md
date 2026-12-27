# D-585 · A PCM track's stated speaker layout is put back after every temporary copy, for every output, so trimmed and staged clips are not refused

**Date:** 2026-12-27
**Status:** in force

**Question:** A trimmed MOV clip with 3.0, quad(side), 5.1(side) or 7.1(wide) PCM passed the check, then the job refused it with 'the chosen section has different track parameters' (and an HEVC MOV with 3.0 PCM stopped when staged), because the temporary Matroska copy cannot state the layout. Should the layout be put back after the copy, for any output?
**Answer:** Yes. `join_restore_pcm_layouts` is called just before the comparison in `stage_for_append` and in both comparisons in `trim_join_clip`, and it now acts for every output (it had acted only for MOV and MP4). What MKV may hold is decided by the check of D-584, not by this function. Proven with trimmed MOV clips of PCM 5.1, 5.1(side), 7.1(wide) and 3.0 (HEVC and H.264), made with the right label and channel order, and with `stage_for_append` on an HEVC MOV with 3.0 PCM.
**Rules out:** refusing a trimmed or staged clip only because a temporary copy could not state a layout its source stated; guessing a layout the source did not state.
**Where:** `join_restore_pcm_layouts` (no output argument now), `stage_for_append`, `trim_join_clip`, `arrange_join_clip` and `convert_join_audio` in `src/engine/remux_helper.py`; `TrimmedPcmKeepsItsLabelTests` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** [D-583](583-pcm-is-allowed-for-every-named-speaker-layout-in-mp4-and-mov-because-those-files-state-the-layout-matroska-stays-as-in-d-582.md).
**Supersedes:** none.

**Issue:** [#740](https://github.com/MeedyaSuite/MeedyaMuxer/issues/740), [#741](https://github.com/MeedyaSuite/MeedyaMuxer/issues/741)
