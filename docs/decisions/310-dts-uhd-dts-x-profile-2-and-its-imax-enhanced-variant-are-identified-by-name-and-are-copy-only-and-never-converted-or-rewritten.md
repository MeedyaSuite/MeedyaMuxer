# D-310 · DTS-UHD (DTS:X Profile 2), its IMAX Enhanced variant and the DTS Headphone family are identified by name; DTS-UHD is protected from any rewrite

**Date:** 2026-12-10
**Status:** in force

**Question:** How does the app tell the DTS kinds apart, and what does it do with a DTS:X Profile 2 (DTS-UHD) track?
**Answer:** (1) One central naming table separates classic DTS, DTS-HD, DTS:X inside DTS-HD Master Audio (with or without IMAX Enhanced), DTS:X Profile 2 / DTS-UHD (with or without IMAX Enhanced), and DTS Headphone / DTS Headphone:X (including 2.0), shown in the Properties tab and used by every check. IMAX is shown only when a tool reports it, never assumed absent. Profile 2 is never described as object audio. (2) Applied from the principle "never lose the only good copy" and the Apple spatial audio precedent: a file with a DTS-UHD track is refused for any rewrite (copy, join, trim, convert) with a plain message and nothing is changed, because FFmpeg cannot copy it into MKV/MP4 and a MOV copy silently loses the settings box. A later option to leave the track out, after showing the loss, is a tracker issue. (3) The naming rules are written as a portable specification for MeedyaSuite-core and every sibling project (D-307, D-306).
**Rules out:** calling `dtsx` plain "DTS:X"; treating DTS-UHD as lossy core DTS; rewriting a DTS-UHD track with any tool that cannot carry its settings box.
**Where:** build 81 (central classifier, refusal, Properties); issues #337, #342.
**Supersedes:** none.

**Issue:** [#337](https://github.com/MeedyaSuite/MeedyaMuxer/issues/337)
