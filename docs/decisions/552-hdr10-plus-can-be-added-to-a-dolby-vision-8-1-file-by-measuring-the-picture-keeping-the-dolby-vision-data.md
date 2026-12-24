# D-552 · HDR10+ can be added to a Dolby Vision 8.1 file by measuring the picture, keeping the Dolby Vision data

**Date:** 2026-12-24
**Status:** in force

**Question:** Owner: "Can we also add HDR10+ to a video that just has Dolby Vision, given both are dynamic HDR?"
**Answer:** Yes, for Dolby Vision files with an HDR10 base (profile 8.1, and profile 7 after the existing change to 8.1). The HDR10+ data is made by measuring the picture (no re-encode) and added with the same measured-HDR10+ step used for plain HDR10 files; the Dolby Vision data is kept. Not offered for 8.4 (HLG base, D-550), 8.2 (SDR base), or profile 5 (D-551). The adaptive HDR section (D-549) shows "Add HDR10+" for such files. Not yet tested on a real file: the research did not run this exact start.
**Rules out:** Dropping the Dolby Vision data to add HDR10+; offering HDR10+ on HLG or SDR based Dolby Vision.
**Where:** Not yet implemented; see the issue named below. Plan steps H5 and H6 of the HDR plan (measured HDR10+).
**Refines:** [D-549](549-the-hdr-section-has-one-adaptive-add-dolby-vision-switch-named-for-the-source-and-hides-options-that-do-not-apply.md).
**Supersedes:** none.
**Related:** D-429, D-550, D-551.

**Issue:** [#710](https://github.com/MeedyaSuite/MeedyaMuxer/issues/710)
