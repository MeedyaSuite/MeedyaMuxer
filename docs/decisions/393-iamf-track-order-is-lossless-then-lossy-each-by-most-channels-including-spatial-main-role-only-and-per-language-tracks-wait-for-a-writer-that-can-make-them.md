# D-393 · IAMF track order: lossless then lossy, each by most channels (spatial included), main role only; one track per language waits for a writer that can make them

**Date:** 2026-12-13
**Status:** in force

**Question:** Should the IAMF extra sound get one track per language, and in what order is the single track chosen?
**Answer:** Owner's words, 13 December 2026: "I would prefer one IAMF per language so if ffmpeg 9.1 can do then, then yes. I only said only the main language if IAMF couldn't do more than one. If FFmpeg 9.1 can encode one IAMF per language, then do so, but only for the 'main' audio 'role' and ... 1) Lossless, highest channel count (incl spatial) 2) Lossy, highest source bitrate/channel count (incl spatial)". The measurement (`docs/plans/iamf-multitrack-measurement.md`) shows FFmpeg 9.1 cannot write one IAMF track per language, so the condition is not met: build 85 makes ONE track per file (D-392), from the main or original language. The order for choosing it: only tracks with the main audio role (not commentary or audio description); a lossless track before a lossy one; within each kind the most channels (spatial sound counts above a plain layout with the same or more speakers); for lossy ties the higher source bit rate; then first in the file. One IAMF track per language, main role only, in the same order, is wanted as soon as a writer that can make them exists (GitHub #561, build 86).
**Rules out:** choosing a commentary or description track; choosing lossy when a usable lossless track exists in the language; per-language tracks through FFmpeg 9.1 (it cannot).
**Where:** build 85, `src/iamf_create.py`, the guide; GitHub #561.
**Refines:** [D-392](392-one-iamf-track-per-file-from-the-main-or-original-language-lossless-first-then-lossy.md).
