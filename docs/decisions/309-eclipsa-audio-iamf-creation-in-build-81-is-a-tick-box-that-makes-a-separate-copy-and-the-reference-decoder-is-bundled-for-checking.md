# D-309 · Eclipsa Audio (IAMF) creation in build 81 is a tick box that makes a separate copy, and the reference decoder is bundled for checking

**Date:** 2026-12-10
**Status:** in force

**Question:** Where does "make an Eclipsa Audio (IAMF) file" appear in build 81, and how is each new file checked?
**Answer:** (1) Build 81 adds a tick box, "Also make an Eclipsa Audio (IAMF) copy". It makes a separate file next to the normal output; the original is never changed. (2) Putting IAMF sound as an extra track inside the movie is build 82. (3) The Alliance for Open Media's reference decoder (libiamf, built without its AAC code) is bundled inside the app so every new file is played back through a real IAMF decoder, as well as the app's own read-back comparison. This needs a licence and notice review (including the maths library it uses), signing, and build-script work first; if the review finds a problem, the decoder is not bundled and the owner is told before anything ships. (4) Build 81 writes IAMF version 1 only; version 2 is staged under #350. (5) The sound coding is a setting, not a fixed choice: follow the source (default), always lossless, or a lossy choice. The owner pointed out that Opus is less widely supported than AAC, so Dolby Digital sources must not always become Opus; AAC is offered if the FFmpeg writer and the check can support it, and the Run Log and screen say what was used.
**Rules out:** a new output-format menu entry for IAMF in build 81; shipping IAMF creation without a real-decoder check; claiming a file works on real IAMF devices (none has been tested).
**Where:** implemented in build 81 (issues #345, #346, #350, #336).
**Supersedes:** none.
**Refined by:** [D-392](392-one-iamf-track-per-file-from-the-main-or-original-language-lossless-first-then-lossy.md) (one IAMF track per file, from the main language, lossless first).
**Refined by:** [D-385](385-aac-stays-out-of-iamf-and-opus-inside-iamf-is-true-vbr-with-its-own-quality-setting.md) (Opus inside IAMF is true VBR).

**Issue:** [#345](https://github.com/MeedyaSuite/MeedyaMuxer/issues/345)
