# D-363 · Extra video tracks converted for Dolby Vision are prepared in a single pass over the source, in build 84

**Date:** 2026-12-12
**Status:** in force

**Question:** Each extra video track converted for Dolby Vision makes the job read the whole source about three more times. A rewrite can read it twice in total whatever the number of tracks, but changes safety-checking code late in the build. Build 84 or build 85?
**Answer:** Build 84. The owner chose it against the recommendation to wait, 12 December 2026. The safety checks do not weaken: every converted track is still compared packet by packet and sample by sample, and a failure on any track stops the job and saves nothing. The change gets its own Opus review round.
**Rules out:** skipping or loosening any existing check to gain speed; saving only the tracks that worked.
**Where:** staging in `src/remux_helper.py` (HDR conversion); build 84 package P20; GitHub #544.
**Refines:** [D-361](361-the-hdr-upgrade-for-any-or-all-video-tracks-is-added-to-build-84.md).
**Supersedes:** none.
