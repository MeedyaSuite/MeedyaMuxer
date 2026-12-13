# D-392 · One IAMF track per file, from the main or original language: lossless first, then lossy

**Date:** 2026-12-13
**Status:** in force

**Question:** The measurement on 13 December 2026 found FFmpeg 9.1 cannot write separate IAMF tracks per language into one MP4 (three audio parts fail and write nothing; two are merged into one track under a single language tag; `docs/plans/iamf-multitrack-measurement.md`). D-387 point 3 had said one IAMF track for each language and type. What should a file get instead?
**Answer:** Owner's words, 13 December 2026: "if FFmpeg 9.1 can only encode one IAMF per file, then lets do [it] for the 'main'/original language, in the following priority order: 1) lossless 2) lossy". So each file gets at most ONE IAMF track. It is made from the main or original-language sound: the track marked as the original (the MeedyaMeta track mark), else the default sound track's language, else the first sound track. Inside that language, a lossless track is chosen before a lossy one; between tracks of the same kind the one with the most speakers is chosen (the existing rule). Only tracks the IAMF rules accept (D-309) can be chosen. The Run Log names the track chosen and why. Separate tracks per language and track type are left for a later build that has its own writer (GitHub #561).
**Rules out:** more than one IAMF track per file; choosing a track from another language while a usable main-language track exists; choosing a lossy track while a usable lossless one exists in the same language.
**Where:** build 85, `src/iamf_create.py` (track choice), `src/remux_helper.py` (planning and the Run Log line), the guide; GitHub #561.
**Refines:** [D-309](309-eclipsa-audio-iamf-creation-in-build-81-is-a-tick-box-that-makes-a-separate-copy-and-the-reference-decoder-is-bundled-for-checking.md), [D-356](356-iamf-sound-as-an-extra-track-inside-the-mp4-movie-is-a-per-job-tick-box-off-by-default-mp4-only-never-the-default-sound.md).
**Refined by:** [D-393](393-iamf-track-order-is-lossless-then-lossy-each-by-most-channels-including-spatial-main-role-only-and-per-language-tracks-wait-for-a-writer-that-can-make-them.md) (order, main role, per-language later)
**Supersedes:** part of [D-387](387-build-85-queue-iamf-and-loudness-details-applied-from-the-principles.md) (point 3, one IAMF track per language and type).
