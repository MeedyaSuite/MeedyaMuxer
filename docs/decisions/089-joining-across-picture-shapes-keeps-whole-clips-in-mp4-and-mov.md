# D-089 · Joining clips of different picture shapes into MP4 or MOV keeps each clip whole, and plain pictures and sound only

**Date:** 2026-12-02
**Status:** in force

**Question:** two clips are the same in every way a join compares except the picture shape (for example 4:3 and 16:9): what should Joining do, and what should it carry? (E.1 step 14, D-043, D-049, D-087.)
**Answer:** applied from the owner's principles ("never publish a wrong file"; "when unsure change nothing"; D-043's rule against two settings under one), not asked. MP4 and MOV hold each shape as its own description (D-087), so Joining into MP4 or MOV is allowed: each clip is put into a transport stream, the streams are put end to end with every packet kept once and counted, and the result goes through the ordinary copy and its checks. Only whole clips with video and sound tracks are carried: start and end times, chapters, subtitles and other tracks are refused with the reason, nothing saved, until they are built. MKV can declare only one shape, so Joining such clips into MKV is refused and says to choose MP4 or MOV. Clips that differ in anything else a join compares are refused as before.
**Rules out:** declaring one shape for clips of two shapes in MKV; dropping start and end times, chapters or tracks without saying; joining across shapes by re-compressing pictures.
**Where:** `join_across_shapes`, `shape_only_differences` and `copy_spliced_shapes` in `src/remux_helper.py`; `tests/test_shape_joins.py`.
**Supersedes:** nothing.

**Issue:** [#70](https://github.com/MeedyaSuite/MacRemuxHelper/issues/70)

**Superseded in part by:** D-101

**Refined by:** D-512
