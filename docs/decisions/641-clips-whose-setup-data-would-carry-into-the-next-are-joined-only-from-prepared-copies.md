# D-641 · Clips whose video setup data would carry into the next clip are joined only from prepared copies

**Date:** 2027-01-01
**Status:** superseded in part by D-642

**Question:** An HEVC clip can state setup data before a picture that is not a keyframe. It stays in force into the clip appended after it, whose pictures then come out wrong, and the packet check (which decodes nothing) passes. Which ways of joining may such clips take?
**Answer:** Applied from the standing principles (never publish a broken file; when unsure change nothing and say so), not asked: MKVToolNix does not append them as they are (every picture is now looked at, not only keyframes), and FFmpeg stream copy is not used where a later clip does not state its own setup in every keyframe. Only MKVToolNix from prepared copies resets it; if that cannot make the join, nothing is joined and the message says why.
**Rules out:** publishing such a join from FFmpeg's append; taking the packet check as proof of the pictures here.
**Implemented in:** `plain_setup_join`, `setup_places`, `ffmpeg_would_mix_setup` and `build_join` in `src/engine/remux_helper.py`; `tests/test_join_passes.py`.
**Supersedes:** nothing.
**Related:** D-101, D-638, D-640.
**Issue:** #808
