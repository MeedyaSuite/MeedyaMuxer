# D-236 · Join start and end points take up to nine decimal places, and the join's own chapters keep the source's exact times

**Date:** 2026-12-07
**Status:** in force

**Question:** D-011 says join start and end points are given "to the millisecond". The owner asked in #390 for nanosecond precision. Does that reach the Join tab and the chapters carried through a join? (#390)
**Answer:** applied from the owner's request in #390 and the principle "never lose the only good copy". (1) The Join tab's Start and End boxes and the trim player's Set Start and Set End take up to nine decimal places; Set Start and Set End write the picture's exact time to nine places. (2) A join time only chooses a picture in the source and is not stored in the output, so no output rounding applies; the worker already reads any number of places exactly and keeps its 1 ms slack for finding the picture. (3) The join's own chapters are carried with the source's exact times (from FFprobe's whole-number times and time base, not its six-place text), and the chapter list passed to FFmpeg uses a one-billionth-of-a-second time base. This changes only the words "to the millisecond" in D-011; choosing by time or by frame number, and defaulting to the whole clip, stand.
**Rules out:** limiting join start and end points to the thousandth of a second; losing the finer part of a source chapter time in a join to an MKV.
**Where:** not built yet (packages WP4 and WP5 of #390; the worker already parses any number of places).
**Supersedes:** D-011, in part (the words "to the millisecond").

**Issue:** [#390](https://github.com/MeedyaSuite/MacRemuxHelper/issues/390)
