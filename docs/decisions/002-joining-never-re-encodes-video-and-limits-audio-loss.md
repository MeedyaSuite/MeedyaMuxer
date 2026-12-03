# D-002 · Joining never re-encodes video, and converts audio only with approval and least loss

**Date:** 2026-11-29
**Status:** in force

**Question:** may joining or trimming re-encode anything?
**Answer:** video stays lossless, trims included. Audio is re-encoded only in explicit cases, and the format chosen must keep overall loss as low as possible after the join and in later re-transcodes by other tools.
**Rules out:** any video re-encode; silent audio conversion; a conversion default that adds more loss than needed.
**Where:** `src/remux_helper.py`: `trim_join_clip`, `plan_lossless_audio`, `convert_join_audio`.
**Supersedes:** nothing.

**Issue:** [#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34)

**Superseded in part by:** D-005

**Superseded in part by:** D-038
