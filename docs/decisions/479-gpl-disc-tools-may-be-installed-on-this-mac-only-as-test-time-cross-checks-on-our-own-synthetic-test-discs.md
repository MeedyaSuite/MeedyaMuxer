# D-479 · GPL disc tools may be installed on this Mac only as test-time cross-checks on our own synthetic test discs

**Date:** 2026-12-20
**Status:** in force

**Question:** On this Mac only, for testing, may we use free third-party programs under a share-alike licence (GPL, for example dvdauthor, or tools built on libdvdread) to double-check the small test discs we make ourselves? Without them our test discs are checked only by our own code, so a mistake in our reading of the disc format could pass unnoticed. (owner, 20 December 2026, question card, after an independent Opus review of the plan; [issue #635](https://github.com/MeedyaSuite/MeedyaMuxer/issues/635))
**Answer:** Yes, for tests only. GPL-licensed tools such as dvdauthor and libdvdread-based listers may be installed on this Mac and used only as test-time cross-checks on our own synthetic test discs.
**Rules out:** bundling, shipping or linking any of these tools or their libraries in MeedyaMuxer, the Plus copy or MeedyaSuite-core; running them on real discs or real disc images; using them, or anything they can load (such as libdvdcss), for copy protection of any kind; the app calling them at run time. This does not narrow [D-469](469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md) in any way: still no decryption or protection bypass, and [D-471](471-dsd-files-are-covered-by-d-226-once-it-is-built-until-then-sacd-users-are-told-the-format-is-not-yet-supported.md) (no FFmpeg DVD reader, no installed FFmpeg for discs) is unchanged.
**Where:** test tooling for stage 1 of [the plan](../plans/disc-angles-and-seamless-branching.md); nothing in the app.
**Supersedes:** none.
**Related:** [D-469](469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md), [D-471](471-dsd-files-are-covered-by-d-226-once-it-is-built-until-then-sacd-users-are-told-the-format-is-not-yet-supported.md), [D-477](477-disc-angle-and-branching-work-is-built-on-our-own-test-discs-and-checked-on-one-real-unprotected-disc-before-publishing.md).
