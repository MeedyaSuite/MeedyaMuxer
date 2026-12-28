# D-551 · Dolby Vision profile 5 conversion is left to MeedyaConverter; libplacebo is bundled in the Plus FFmpeg and FFmpeg-complete

**Date:** 2026-12-24
**Status:** in force

**Question:** Dolby Vision profile 5 cannot be changed to a normal profile by rewriting data; it needs a re-encode with colour conversion that needs libplacebo, which our FFmpeg lacks. Owner: "Leave this to MeedyaConverter. BUT if libplacebo is needed, can we bundle it? IF its part of FFMpeg, include it in our FFmpeg-complete along with the other tools".
**Answer:** MeedyaMuxer keeps profile 5 (and similar Dolby-only-colour) files unchanged with a one-line reason; the conversion is built in MeedyaConverter. libplacebo is an FFmpeg component, so it is added to the Plus FFmpeg and to FFmpeg-complete with the other components, under the existing everything rule; licence (LGPL 2.1+) and the macOS graphics path (Vulkan through MoltenVK, shaderc, lcms2) are checked when it is built.
**Rules out:** Converting profile 5 inside MeedyaMuxer; leaving libplacebo out of the Plus FFmpeg.
**Where:** Not yet implemented; see the issue named below. Also correct the wrong 'multiview' refusal reason for profile 5 files tagged dvh1 (stream_blocker).
**Refines:** [D-549](549-the-hdr-section-has-one-adaptive-add-dolby-vision-switch-named-for-the-source-and-hides-options-that-do-not-apply.md).
**Supersedes:** none.
**Related:** D-307, D-499, D-500, D-501, D-117.

**Issue:** [#711](https://github.com/MeedyaSuite/MeedyaMuxer/issues/711)
