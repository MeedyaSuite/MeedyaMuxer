# D-047 · MKV joins choose the cut method automatically for each cut

**Date:** 2026-12-01
**Status:** in force

**Question:** for MKV output, should starts between keyframes by lossless re-compression be on by default, off with a setting, or asked at each join?
**Answer:** the app decides case by case, as previously stated: no re-compression where the trim or join point is on a keyframe, otherwise lossless re-compression at that point for MKV output. In the owner's words: "determine on a case by case basis as previously stipulated, between this, and ni lossless re-encode at the trim/join points (where trim/join points are at keyframes) for mkv output" ("ni" read as "no").
**Rules out:** a setting that is off by default, and asking at each join.
**Where:** not built yet; `docs/plans/exact-starts.md`.
**Supersedes:** nothing.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)
