# D-318 · Headphone-processed and binaural sound are grouped as "Made for headphones", and headphone-processed has its own MeedyaMeta tag

**Date:** 2026-12-10
**Status:** in force

**Question:** The owner suggested that sound "processed for headphones" is like binaural and could be flagged with MeedyaMeta custom tags. How does the app treat headphone-processed sound?
**Answer:** The owner chose: group both under "Made for headphones", each saying how we know. When the app writes a copy of headphone-processed sound it writes a new MeedyaMeta tag, `isHeadphoneProcessed`; it never writes `isBinaural` unless the file already says so or the person marks it. MeedyaDL's meaning of `isBinaural` (Apple's binaural version) stays correct. The tag name is to be defined in MeedyaSuite-core's tag documentation (D-307).
**Rules out:** writing `isBinaural` for a Dolby or DTS headphone mix; showing the two as one indistinguishable kind.
**Where:** build 81 (stereo kinds, Properties, Metadata editor).
**Supersedes:** none.
**Refines:** [D-316](316-two-channel-sound-is-named-by-kind-and-a-meedyadl-binaural-tag-earns-a-badge-that-says-it-comes-from-the-tag.md).

**Issue:** [#504](https://github.com/MeedyaSuite/MeedyaMuxer/issues/504)
