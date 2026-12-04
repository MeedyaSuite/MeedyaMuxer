# D-144 · A re-compressed start states the source's pixel shape exactly as the source states it

**Date:** 2026-12-04
**Status:** in force

**Question:** an exact MKV HEVC start failed its own check ("differ in sample aspect ratio") on a source stating the pixel shape 34364:34627. How must the re-compressed pictures state the pixel shape, and how is it checked? (#309)
**Answer:** applied from the owner's principles (keep the source exactly; never weaken a check), not asked. The cause was FFmpeg's `setsar` filter, which rounds any ratio with a term above 100 (its default `max=100`), so the encoder wrote 99:100. The re-compressed pictures now carry the source keyframe's own statement field by field (none, a table entry, or a pair, unreduced), passed to x265 directly, and FFmpeg passes none of its own. The check compares the statement field by field; the only equivalence is "not stated" = "unspecified" (H.265 E.3.1). A statement, or a pixel format, that the encoder cannot write is found by the join check from the headers, before the join, and the person agrees to the keyframe start or cancels. A failed exact start is reported as FAILED, with the frames that can repeat, and again in the final summary.
**Rules out:** rounding the pixel shape; comparing it through FFprobe's text or the container's value; reading the whole file to learn one keyframe's shape; a keyframe start that was predicted being used without asking.
**Where:** `src/lossless.py`; `recompression_forecast`, `exact_start_notice` and `failed_starts_summary` in `src/remux_helper.py`; `approveKeyframeStarts` in `src/MacRemuxHelperApp.swift`; `tests/test_lossless.py`; plan `docs/plans/exact-start-pixel-shape.md`.
**Supersedes:** nothing (it changes how #215 point 3 is met).

**Issue:** [#309](https://github.com/MeedyaSuite/MacRemuxHelper/issues/309)
