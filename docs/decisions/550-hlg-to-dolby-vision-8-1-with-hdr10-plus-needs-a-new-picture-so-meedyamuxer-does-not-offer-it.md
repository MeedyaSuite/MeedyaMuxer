# D-550 · HLG to Dolby Vision 8.1 plus HDR10+ needs a new picture, so MeedyaMuxer does not offer it

**Date:** 2026-12-24
**Status:** in force

**Question:** Should the app re-encode an HLG video to make Dolby Vision 8.1 plus HDR10+ (about 30 minutes to hours per 4K film, small quality loss)? Owner: "No, leave it to MeedyaConverter".
**Answer:** MeedyaMuxer's HDR section stays copy-only (the video picture is never re-encoded). It offers Dolby Vision 8.4 from HLG and HDR10+ from HDR10 by adding data only. The re-encode route is built in MeedyaConverter, using the shared code in MeedyaSuite-core where possible (D-307).
**Rules out:** A 'Re-encodes the picture' group in MeedyaMuxer's HDR section.
**Where:** Not yet implemented as an exclusion needs no code; the copy-only options follow D-549 and the HDR plan (steps H1 to H6).
**Refines:** [D-549](549-the-hdr-section-has-one-adaptive-add-dolby-vision-switch-named-for-the-source-and-hides-options-that-do-not-apply.md).
**Supersedes:** none.
**Related:** D-307, D-499, D-500, D-501, D-117.

**Issue:** [#711](https://github.com/MeedyaSuite/MeedyaMuxer/issues/711)
