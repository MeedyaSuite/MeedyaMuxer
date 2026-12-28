# D-593 · FFmpeg's built-in AAC encoder is the last resort after FDK and Apple's

**Date:** 2026-12-28
**Status:** in force

**Question:** FFmpeg's own built-in AAC encoder (called `aac`, part of the libavcodec library, LGPL, already inside every MeedyaMuxer build, normal and Plus) was never used: the app uses Fraunhofer FDK AAC where present (Plus only), otherwise Apple's AAC encoder. It gives lower sound quality than both at the same file size, and its variable-quality mode is experimental. Where should it sit in the order of AAC encoders to try?
**Answer:** Last resort only (owner's answer, 29 December 2026). The order is 1) Fraunhofer FDK AAC (`libfdk_aac`), 2) Apple's AudioToolbox (`aac_at`), 3) FFmpeg's built-in `aac`. The built-in one is used only when Apple's is unavailable (the FFmpeg lacks it, or the Mac cannot run it) or fails while encoding: then that one encode is repeated with the built-in encoder and the Run Log says "Apple's AAC encoder failed, FFmpeg's built-in encoder was used instead." It is never silent and never skips the track. It makes a fixed bit rate per channel matched to the chosen FDK level (26, 36, 52, 68 or 104 kbit/s per channel for levels 1 to 5), with the two-loop coder and the LC profile, because its variable-quality mode is experimental. Its start-up lead-in is 1024 samples (measured), against 2112 for Apple's and 2048 for FDK.
**Rules out:** the built-in encoder ahead of Apple's; a Settings choice for the order (the owner chose last-resort-only, not a setting); using the built-in encoder's variable-quality mode.
**Where:** `src/engine/remux_helper.py` (`AAC_ENCODER_NAMES`, `NATIVE_AAC_LAYOUTS`, `available_aac_encoder`, `aac_encoder_args`, `aac_priming_samples`, `native_aac_retry`, the staged mux step); `tests/test_aac_last_resort.py`; the User Guide (Settings, Audio, AAC quality) and the Settings note; GitHub #514.
**Refines:** [D-384](384-aac-copies-use-fdk-true-vbr-at-the-setting-level-when-fdk-is-on-the-mac-and-apples-encoder-at-the-matching-level-when-not.md) and [D-117](117-the-app-offers-no-fdk-aac-and-keeps-apples-aac-encoder.md).
**Supersedes:** none.
**Refined by:** [D-595](595-apples-aac-encoder-is-not-used-for-quad-4-0-6-0-and-6-1-because-it-silences-speakers-there-the-built-in-encoder-makes-those-copies.md).
