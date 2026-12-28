# D-583 · PCM is allowed for every named speaker layout in MP4 and MOV, because those files state the layout; Matroska stays as in D-582

**Date:** 2026-12-27
**Status:** in force (MKV setting decided, built later)

**Question:** D-582 refused PCM for layouts a player would guess wrongly (3.0, 3.0(back), quad(side), 3.1, 7.1(wide) and others). Is there a reason to refuse them everywhere, or can they be allowed wherever the file can say which speaker is which?
**Answer:** MP4 and MOV can state every one of those layouts (written and read back with real files, with each channel's tone in the right place), so PCM is allowed there for every named layout of the right channel count. The approved layout is told to FFmpeg for that track before it reads the joined file (no re-encode), and the finished file is checked to carry exactly that label. Plain Matroska cannot state the layout, so the D-582 refusal stays exactly as it was ("This track does not say which speaker each channel is for, so PCM could play from the wrong speakers. Choose FLAC to keep it."). For Matroska the owner decided: make it a setting. The Microsoft form of PCM in Matroska can state the layout, but FFmpeg will not write it, so it needs our own writer; it is not built here and is tracked as a follow-up, default off (FLAC only).
**Rules out:** refusing PCM in MP4 or MOV for a layout the file can state; guessing a layout; writing the Microsoft form in Matroska without the setting; changing the Matroska refusal in this step.
**Where:** `QUICKTIME_PCM_LAYOUTS`, `join_target_layout_is_guessed_right` (now takes the output extension), `join_stated_layouts`, the speaker-layout check in `convert_join_audio`, `verify_join_output`, `_remux` (`approved_layouts`) and `run_join_job`, in `src/engine/remux_helper.py`; `tests/test_join_pcm_speaker_layout.py`.
**Refines:** [D-582](582-pcm-with-no-stated-speaker-layout-is-allowed-only-for-layouts-a-player-guesses-right-from-the-channel-count.md).
**Supersedes:** none.
**Refined by:** [D-603](603-24-bit-32-bit-and-float-pcm-is-stored-as-alac-in-mp4-and-mov-and-flac-in-mkv.md)

**Issue:** [#734](https://github.com/MeedyaSuite/MeedyaMuxer/issues/734), [#735](https://github.com/MeedyaSuite/MeedyaMuxer/issues/735), [#736](https://github.com/MeedyaSuite/MeedyaMuxer/issues/736), [#737](https://github.com/MeedyaSuite/MeedyaMuxer/issues/737)
