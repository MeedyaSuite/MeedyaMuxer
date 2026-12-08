# D-293 · A cut first Opus section pulls each later clip back by the part of its raised codec delay that MKVToolNix adds as a gap

**Date:** 2026-12-08
**Status:** in force

**Question:** When the first clip of a join is cut partway through its Opus sound, its sound starts with a longer start-up stretch (the codec delay is raised to the pre-roll). MKVToolNix appends the next clip after the latest block end, so the next clip landed 80 to 190 ms late: the sound of every later clip ran about 80 ms ahead of its pictures, and 60 ms and 120 ms packets were refused with the wrong reason. Should the app correct this?
**Answer:** applied from the owner's principles (sound and pictures in step; nothing re-encoded; never weaken a check), not asked. Yes. `trim_join_clip` records how far each cut Opus track's start skip was raised above the source's own (`opus_delay_raised`, carried through the staged copies). `append_join_clips` reads the previous clip's last 3 seconds (`clip_track_ends`: the latest Opus end and the latest end of any other track), and `append_pull_back` works out how many ms the raise moved the append point: the append point with the delay minus the append point without the raise, never below 0, 0 when there is no Opus sound. Every track of the later clip is moved earlier by that many ms with `--sync`. The existing Opus shift (first clip's delay minus the clip's own) stays. The packet checks and their tolerances are unchanged. Measured and tested on generated clips (20 and 60 ms packets, two and three clips): sound gap and picture hole under 10 ms, and the second clip's sound within 1 ms of its picture.
**Rules out:** weakening the overlap or packet checks to let a late clip pass; moving only the sound; applying the correction to clips whose first section is not cut.
**Where:** `trim_join_clip`, `CARRIED_CLIP_FACTS`, `append_pull_back`, `clip_track_ends`, `append_join_clips` in `src/remux_helper.py`; `tests/test_opus_cuts.py` (`FirstSectionCutTests`, `AppendPullBackTests`); `docs/USER_GUIDE.md` (Opus bullet under "Sound at join points").
**Supersedes:** none.
**Refines:** [D-094](094-opus-cuts-keep-80-ms-of-pre-roll-in-mkv.md) (item 1).

**Issue:** [#467](https://github.com/MeedyaSuite/MacRemuxHelper/issues/467)
