# D-008 · When the majority format cannot be made, default to PCM and offer other clips

**Date:** 2026-11-29
**Status:** in force

**Question:** what is offered when the majority format cannot be created?
**Answer:** lossless PCM by default, and also another clip’s format. DTS is never created.
**Rules out:** creating DTS with the experimental encoder.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
