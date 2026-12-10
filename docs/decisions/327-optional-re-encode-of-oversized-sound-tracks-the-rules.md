# D-327 · Optional re-encode of oversized sound tracks: the rules

**Date:** 2026-12-10
**Status:** in force

**Question:** What are the detailed rules for D-323?
**Answer:** Applied from the owner's principles after research and tests; listed so they can be vetoed. Keep is the default. A re-encode replaces the track (never adds beside it). Targets: Dolby Digital, Dolby Digital Plus or AAC; no DTS target (FFmpeg's DTS encoder is experimental). No track with more than 6 channels (FFmpeg drops channels silently). No rate at or above the source's. Never offered for lossless, Atmos or other spatial, DTS:X, Auro-3D, IAMF, AAC, Opus, MP3 or unrecognised tracks, audio-only outputs, or joins. AAC is allowed for matrix-flagged tracks but marked "not recommended". Anything that cannot be carried over is listed before the user chooses. If the check afterwards fails, the source track is kept. The "may be oversized" suggestion is a setting, on by default, and only hints. AAC uses Apple's constrained variable rate with the chosen rate as target.
**Measured:** FFmpeg 9.1 writes no Dolby dynamic range or compression values; Dolby Digital has no practical variable rate; its Dolby Digital Plus and DTS encoders are constant rate.
**Rules out:** re-encoding anything without the user choosing it.
**Where:** build 82; rate table in `src/audio_reencode.py`.
**Refines:** [D-323](323-oversized-audio-tracks-can-optionally-be-re-encoded-to-a-chosen-format-and-bitrate-and-keeping-the-source-stays-the-default.md)
**Supersedes:** none.

**Issue:** [#512](https://github.com/MeedyaSuite/MeedyaMuxer/issues/512)
