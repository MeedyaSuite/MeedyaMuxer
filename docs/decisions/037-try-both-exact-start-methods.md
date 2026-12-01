# D-037 · Try both ways of starting on any frame, then recommend

**Date:** 2026-12-01
**Status:** in force

**Question:** which approach should let a joined section start on any frame without losing data?
**Answer:** the owner asked for both to be tried (a hidden lead-in, and lossless re-compression of the frames before the next keyframe) and a recommendation made, and is content to support both with the app choosing the better one for each job. Nothing is to be built into the app on this record alone.
**Rules out:** lossy re-encoding; re-encoding a whole file.
**Where:** experiment results in https://github.com/MeedyaSuite/MacRemuxHelper/issues/34 and `docs/PROJECT_PLAN.md`.
**Supersedes:** nothing. D-002 stands until the owner accepts re-compression of boundary frames.

**Issue:** [#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34)
