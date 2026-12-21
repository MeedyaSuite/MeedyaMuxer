# D-008 · When the majority format cannot be made, default to PCM and offer other clips

**Date:** 2026-11-29
**Status:** in force

**Question:** what is offered when the majority format cannot be created?
**Answer:** lossless PCM by default, and also another clip’s format. DTS is never created.
**Rules out:** creating DTS with the experimental encoder.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.
**Superseded in part by:** [D-485](485-a-join-may-make-dts-sound-with-ffmpegs-own-experimental-encoder-and-the-matching-format-is-pre-selected.md)

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
