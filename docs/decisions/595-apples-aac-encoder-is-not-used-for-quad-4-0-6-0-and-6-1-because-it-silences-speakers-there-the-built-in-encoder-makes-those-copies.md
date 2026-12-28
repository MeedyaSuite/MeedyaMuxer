# D-595 · Apple's AAC encoder is not used for quad, 4.0, 6.0 and 6.1, because it silences speakers there; the built-in encoder makes those copies

**Date:** 2026-12-28
**Status:** in force

**Question:** Apple's AAC encoder (called `aac_at`) turns some speakers into complete silence in the extra AAC copies the app makes: both back speakers of a quad layout, the back-centre speaker of 4.0, 6.0 and 6.1 (measured at minus infinity dB), and the job still says it succeeded. The original track is kept beside the copy. FFmpeg's built-in `aac` encoder keeps every speaker in those layouts. What should the app do for them?
**Answer:** Use the built-in encoder for them (owner's answer, 30 December 2026, GitHub #748). For quad (also written quad(side)), 4.0, 6.0 (also hexagonal) and 6.1 (also 6.1(back)) the AAC copy is made by FFmpeg's built-in `aac` encoder, with the fixed bit rate, sample format and layout renaming of D-593. Fraunhofer FDK stays first where it is present; Apple's encoder stays the choice for every other layout; the Run Log says for each such track "AAC copy of track N (quad): FFmpeg's built-in encoder was used, because Apple's encoder loses speakers in this layout." The choice is made per track, so the retry, the rate check and the start-up lead-in all follow the encoder that track really uses.
**Rules out:** skipping the AAC copy of those layouts; only warning and still using Apple's encoder; Apple's encoder for those layouts.
**Where:** `src/engine/remux_helper.py` (`APPLE_AAC_LOSSY_LAYOUTS`, `NATIVE_AAC_LAYOUTS` now with 7.0, hexagonal, quad(side), 6.1(back), `companion_parameters`, `aac_rate`, the staged mux step); `tests/test_aac_apple_lossy_layouts.py`; the User Guide (Settings, Audio, AAC quality) and the Settings note; GitHub #748 and #514.
**Refines:** [D-593](593-ffmpegs-built-in-aac-encoder-is-the-last-resort-after-fdk-and-apples.md) (the order changes only for these layouts).
**Supersedes:** none.
