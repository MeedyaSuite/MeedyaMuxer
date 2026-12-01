# D-052 · Auro-3D is shown and overridden per audio track

**Date:** 2026-12-01
**Status:** in force

**Question:** when a clip has several lossless audio tracks, how would a clip-wide tick box or override know which track is Auro-3D?
**Answer:** it cannot, so detection and the manual override work on each track. The clip's right-click "Treat as Auro-3D" lists its lossless audio tracks (language, format, channels, title) to choose from, and the label shows which track was detected or chosen. Raised by the owner; the per-track form follows from their point.
**Rules out:** marking every track of a clip at once, as the tick box does today, and offering the override for tracks that cannot carry Auro-3D.
**Where:** not built yet; package A1 in `docs/plans/run-plan.md`.
**Supersedes:** nothing.

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
