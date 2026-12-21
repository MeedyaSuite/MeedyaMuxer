# D-491 · The encoder default downmix levels (centre -4.5 dB, surround -6 dB) are an agreed loss in a join conversion, and any other levels still refuse

**Date:** 2026-12-20
**Status:** in force

**Question:** FFmpeg and HandBrake write two downmix levels into every Dolby Digital (AC-3) 5.1 file by default: the centre channel turned down 4.5 dB and the surround channels 6 dB when the sound is folded down to stereo. DTS, PCM and FLAC cannot store them. The gate treated them as a unique feature and refused, so a join of a DTS clip with Dolby clips made by FFmpeg or HandBrake could not be made DTS, and PCM, AAC, FLAC or DTS clips could not be matched to such an AC-3 file. They are the encoder's defaults, not something anyone chose. What should happen?
**Answer:** Allow, list as an agreed loss. The conversion goes ahead, and the join box lists "downmix levels (centre -4.5 dB, surround -6 dB)" as a loss the person must agree to. This applies both when such an AC-3 track is converted to DTS, PCM or FLAC, and when a clip is converted to match an AC-3 file that carries these levels (the converted track gets the matched file's levels, which the clip did not state). Only the exact default pair counts (every stated centre level -4.5 dB, every stated surround level -6 dB, no downmix preference); any other levels are deliberate and still refuse the conversion, as D-486 says, and an ordinary -3 dB pair stays ordinary.
**Rules out:** converting these defaults silently; refusing them.
**Where:** `is_default_downmix`, `unique_features`, `downmix_difference_is_default` and `join_target_gate` in `src/engine/audio_reencode.py`; `join_gate` and `join_label_phrases` in `src/engine/remux_helper.py`; tests `tests/test_join_default_downmix.py`; plan `docs/plans/join-audio-match.md`. Measured: FFmpeg's AC-3 encoder writes centre 0.594603 and surround 0.500000.
**Supersedes:** nothing. It narrows the refusal rule in the Related earlier decision for these two values only.
**Related:** D-486, D-485, D-489, D-490.

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
