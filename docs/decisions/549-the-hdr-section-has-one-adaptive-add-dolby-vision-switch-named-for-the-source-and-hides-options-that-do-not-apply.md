# D-549 · The HDR section has one adaptive "Add Dolby Vision" switch named for the source, and hides options that do not apply

**Date:** 2026-12-24
**Status:** in force

**Question:** The HDR section lists two "Add Dolby Vision 8.1" switches (from HDR10+, from HDR10) plus greyed-out switches. Owner's own words: "Why so many. can this not adjust based on the input file? If the input contains HDR10+ ... label it as such. If the input file contains HDR10, label as such ... What about HLG and adding Dolby Vision from that". Chosen option: "Option 1, but no need to include 'scene data' in the HDR10+ source label."
**Answer:** One switch, "Add Dolby Vision", whose label names the source the file has: "Add Dolby Vision 8.1 (from HDR10+)", "Add Dolby Vision 8.1 (from HDR10)" or "Add Dolby Vision 8.4 (from HLG)". If a file has HDR10+ that is the one used (HDR10 is its base). Options that cannot apply to the file are hidden instead of greyed: Remove Dolby Vision only if the file has it, Change 7 to 8.1 only for profile 7, Remove HDR10+ only if it has HDR10+. A non-HDR file shows one short line. HLG to Dolby Vision 8.4 is new (dovi_tool profile 8.4) and is marked as needing a real-file test; Apple devices play 8.4, some other players do not. Follows D-518 for overrides. The owner also asked to add any other HDR conversions that existing or other tools allow; that is planned separately and recorded as further decisions.
**Rules out:** Separate always-visible switches per source; greyed-out HDR switches that cannot apply to the file.
**Where:** Not yet implemented; see the issue named below. Swift: HDRToggles.swift / QueueOptionControls; engine: generate_dolby_vision in src/engine/remux_helper.py.
**Refines:** [D-361](361-the-hdr-upgrade-for-any-or-all-video-tracks-is-added-to-build-84.md) and [D-362](362-adding-dolby-vision-to-a-whole-batch-reaches-the-main-video-only-unless-a-setting-says-every-video-track.md), which still stand for everything else.
**Supersedes:** none.
**Related:** D-429, D-518.

**Issue:** [#710](https://github.com/MeedyaSuite/MeedyaMuxer/issues/710)
