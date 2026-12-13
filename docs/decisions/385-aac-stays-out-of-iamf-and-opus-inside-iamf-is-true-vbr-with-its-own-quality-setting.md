# D-385 · AAC stays out of IAMF, and Opus inside IAMF is true VBR with its own quality setting

**Date:** 2026-12-13
**Status:** in force

**Question:** Once a check exists that decodes AAC inside IAMF with FFmpeg and then renders an uncompressed copy through the reference decoder, should lossy sources get AAC inside IAMF instead of Opus?
**Answer:** Owner's words, 13 December 2026: "Keep Opus at True VBR using a similar encoder level (and/or make a new setting available to specify Opus encode level)." So lossy sources keep Opus inside IAMF, written as true variable bit rate (not constant), at a level close to the AAC copy's bit rate per channel, with a new Settings choice for the Opus level (default chosen to match the AAC default). AAC inside IAMF is not built; D-312's hold stays and no further check is built for it.
**Rules out:** AAC inside IAMF; a constant-rate Opus copy; building the FFmpeg-plus-PCM-twin check for AAC.
**Where:** build 85; `src/iamf_create.py` (`choose_coding`, the Opus encoder arguments), Settings Audio, the guide; GitHub #561.
**Refines:** [D-312](312-the-bundled-iamf-reference-decoder-has-its-one-copied-routine-replaced-with-our-own-version-and-aac-iamf-output-waits-for-an-aac-capable-check.md), [D-309](309-eclipsa-audio-iamf-creation-in-build-81-is-a-tick-box-that-makes-a-separate-copy-and-the-reference-decoder-is-bundled-for-checking.md).
**Supersedes:** none.
