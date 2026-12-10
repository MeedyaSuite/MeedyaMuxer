# D-311 · DTS headphone mixes are shown as "mixed for headphones" from the stream flag; "Headphone:X" only when the track's own name says so; Headphone:X 2.0 cannot be detected from a file

**Date:** 2026-12-10
**Status:** in force

**Question:** How does the app detect and handle DTS Headphone and DTS Headphone:X (including 2.0)?
**Answer:** Applied from the principle "say only what can be shown" after research found: neither is a separate codec; the only file signs are one generic flag in DTS-HD packets (and the same value in the MP4/MOV `ddts` box, and the binaural setting of DTS-UHD) meaning "processed for headphone playback", plus the track title. So: (1) a track with that flag is shown as "mixed for headphones", never as "Headphone:X"; (2) "DTS Headphone:X" is shown only when the track's own title says so, marked as named-only; (3) Headphone:X 2.0 is live processing in headsets and PC software, not a content format, so Properties says it cannot be detected from a file; (4) copy, remux, trim and join stay allowed and the flag is added to the app's own before/after comparison; converting is allowed only as an extra copy and the Run Log says the marking is not kept; the track is never matrix-decoded, down-mixed or merged with the main stereo track as a duplicate.
**Rules out:** claiming a file is Headphone:X or 2.0 from the stream alone; treating "Lh Rh" speaker names (height speakers) or "2.0" in a title as headphone signs; writing the Dolby Headphone AC-3 flag for it.
**Where:** build 81 with the DTS naming table (D-310); real-sample checks under #342.
**Supersedes:** none.
**Refines:** [D-310](310-dts-uhd-dts-x-profile-2-and-its-imax-enhanced-variant-are-identified-by-name-and-are-copy-only-and-never-converted-or-rewritten.md).

**Issue:** [#337](https://github.com/MeedyaSuite/MeedyaMuxer/issues/337)
