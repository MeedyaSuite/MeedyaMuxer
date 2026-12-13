# D-312 · The bundled IAMF reference decoder has its one copied routine replaced with our own version, and AAC IAMF output waits for an AAC-capable check

**Date:** 2026-12-10
**Status:** in force

**Question:** The licence review of the Alliance for Open Media's reference decoder (libiamf, built without AAC and without its headphone renderer) found one file, `convex_hull.c`, copied from a tutorial website with no permission to reuse. What do we do?
**Answer:** The owner chose to replace that one routine with our own version, written from the textbook method by a builder who has not read the copied file, and keep everything else as published. The decoder is bundled as a separate program (`iamfdec`, run as its own process like the other bundled tools), built from pinned sources with a script that downloads nothing into the repository, with its licence and patent notices shipped inside the app. Telling the Alliance for Open Media about the copied file is a public post and needs the owner's approval first. Because the bundled decoder has no AAC, AAC-coded IAMF output is not offered while it is the check (follows D-309: only if the check can support it); lossy sources use the coding the check can verify, and the setting and Run Log say so.
**Rules out:** bundling the copied routine; posting to the Alliance without approval; offering AAC IAMF output that the bundled check cannot verify.
**Where:** build 81 (`tools/build-iamfdec.zsh`, `third_party/libiamf/`, `BuildApp.command`, the IAMF check in `src/iamf_create.py`); issue #345.
**Supersedes:** none.
**Refined by:** [D-385](385-aac-stays-out-of-iamf-and-opus-inside-iamf-is-true-vbr-with-its-own-quality-setting.md) (AAC stays out; Opus is true VBR with a setting).
**Refines:** [D-309](309-eclipsa-audio-iamf-creation-in-build-81-is-a-tick-box-that-makes-a-separate-copy-and-the-reference-decoder-is-bundled-for-checking.md).

**Issue:** [#345](https://github.com/MeedyaSuite/MeedyaMuxer/issues/345)
