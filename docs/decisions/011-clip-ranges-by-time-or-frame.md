# D-011 · Clip ranges are chosen by time or frame and default to the whole clip

**Date:** 2026-11-29
**Status:** in force

**Question:** how are start and end points given?
**Answer:** by time to the millisecond or by frame number, user selectable, defaulting to the very start and very end of each clip.
**Rules out:** time only; a default that trims anything.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.
**Superseded in part by:** [D-236](236-join-start-and-end-points-take-up-to-nine-decimal-places-and-the-joins-own-chapters-keep-the-sources-exact-times.md) (the words "to the millisecond": join times take up to nine decimal places).

**Issue:** [#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34)
