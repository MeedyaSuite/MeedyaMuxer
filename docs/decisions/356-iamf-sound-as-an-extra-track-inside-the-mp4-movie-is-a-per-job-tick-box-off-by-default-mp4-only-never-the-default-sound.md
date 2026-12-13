# D-356 · IAMF sound as an extra track inside the MP4 movie is a per-job tick box, off by default, MP4 only, never the default sound

**Date:** 2026-12-12
**Status:** in force

**Question:** Can IAMF sound (Eclipsa Audio, an immersive sound format) be put inside the same MP4 movie as the picture and the original sound, as one file? And under what conditions?
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. Yes, as a tick box on each job, off by default. It is offered only for MP4. MKV and MOV refuse it with a plain message. The IAMF sound is never the default sound: the original sound stays the default track. The separate IAMF sound-only copy box stays as it is. This goes ahead only if the first measurement (plan P8) passes; otherwise it moves to build 85. D-309 point 2 gave this to build 82; it is now build 84, or build 85 if the measurement fails.
**Rules out:** Making IAMF the default sound; offering the tick box for MKV or MOV; removing the separate sound-only copy box.
**Where:** Build 84. Plan P8 (the measurement) and P9 (`iamf_create.build_command` with the movie form; `remux_helper`; `verify_file`). GitHub #345 and #502.
**Refines:** [D-309](309-eclipsa-audio-iamf-creation-in-build-81-is-a-tick-box-that-makes-a-separate-copy-and-the-reference-decoder-is-bundled-for-checking.md).
**Supersedes:** none.
**Refined by:** [D-392](392-one-iamf-track-per-file-from-the-main-or-original-language-lossless-first-then-lossy.md) (one IAMF track per file, from the main language, lossless first).
**Refined by:** [D-387](387-build-85-queue-iamf-and-loudness-details-applied-from-the-principles.md) (one IAMF track per language and type).
