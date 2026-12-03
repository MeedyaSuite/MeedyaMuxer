# D-034 · Joining has a player for choosing start and end

**Date:** 2026-11-30
**Status:** in force

**Question:** can start and end be chosen by watching each clip instead of typing them?
**Answer:** yes: the owner asked for an embedded player with frame-by-frame stepping and keyboard shortcuts. The assistant chose to decode with FFmpeg, so every joinable file plays and frames count as the join counts them, and to show where the cut will really fall.
**Rules out:** requiring typed values only.
**Where:** `src/TrimPlayer.swift`.
**Supersedes:** nothing.

**Issue:** [#64](https://github.com/MeedyaSuite/MacRemuxHelper/issues/64)
