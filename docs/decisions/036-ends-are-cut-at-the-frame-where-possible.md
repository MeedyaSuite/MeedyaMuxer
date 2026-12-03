# D-036 · Join sections end at the chosen frame where the video allows

**Date:** 2026-12-01
**Status:** in force

**Question:** can trimming and joining be frame accurate?
**Answer:** the owner asked for frame accuracy. Within D-002 (video is never re-encoded) the assistant made ends exact wherever no reordered pictures cross the cut, and the earliest clean point otherwise. Starts still need a keyframe; the player offers the next one. Whether D-002 should give way, so that a start can fall on any frame by re-encoding a few pictures, has been put to the owner and is not yet answered.
**Rules out:** extending a section's end to the next keyframe when an earlier lossless cut exists.
**Where:** `src/remux_helper.py` (`plan_clip_trim`), `src/TrimPlayer.swift`.
**Supersedes:** nothing.

**Issue:** [#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34)
