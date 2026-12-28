# D-384 · AAC copies use FDK true VBR at the Settings level when FDK is on the Mac, and Apple's encoder at the matching level when not

**Date:** 2026-12-13
**Status:** in force

**Question:** The extra AAC sound tracks the app adds for compatibility are made by Apple's encoder at a fixed quality (q 9, about 87 kb/s stereo, 175 kb/s for 5.1; #514). Which encoder and which quality should they use?
**Answer:** Owner's words, 13 December 2026: "IF FDK is available, encode in FDK AAC-LC true VBR at the level set within the application Settings. Given FDK is on a scale of 1-5, use the FDK setting to calculate the equivalent level in Apple's AAC encoder based on its own scale. ... default to using FDK if FDK is available on the local system but fall back to Apple's own encoder if no FDK." So: one Settings choice, the existing FDK level 1 to 5 (default 3), is the single "AAC quality". With FDK present (the private Plus copy, D-333, or an FFmpeg on the Mac that has libfdk_aac) the copy is FDK AAC-LC true VBR at that level. Without FDK (every published build), Apple's encoder is used at the level on ITS own scale that gives the closest bit rate per channel to the chosen FDK level, found by measuring both encoders on real film sound (not noise) and written into a table, not guessed. The Run Log says which encoder and level were used.
**Rules out:** a fixed Apple level that ignores the Settings choice; shipping FDK in any published build (D-117 stands); a second separate quality setting for Apple's encoder.
**Where:** build 85, package P8; `src/remux_helper.py` (`aac_encoder_args`, `fdk_vbr_mode`), Settings Audio, the guide; GitHub #514.
**Refines:** [D-117](117-the-app-offers-no-fdk-aac-and-keeps-apples-aac-encoder.md).
**Supersedes:** none.
**Refined by:** [D-593](593-ffmpegs-built-in-aac-encoder-is-the-last-resort-after-fdk-and-apples.md) (FFmpeg's built-in AAC encoder as the last resort).
