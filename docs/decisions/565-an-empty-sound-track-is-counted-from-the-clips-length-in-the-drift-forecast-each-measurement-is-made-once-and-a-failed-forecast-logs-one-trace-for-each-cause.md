# D-565 · An empty sound track is counted from the clip's length in the drift forecast, each measurement is made once, and a failed forecast logs one trace for each cause

**Date:** 2026-12-27
**Status:** in force

**Question:** When the person matches tracks by hand, the forecast of sound drift failed ("The sound drift of this join could not be forecast", 14 and 18 times in single checks of the Lion King clips, each with a full error trace) or measured the wrong track, because it asked FFprobe for the track's number in the joined file, not in the clip's own file. With the number corrected the same clips forecast up to 25 ms of drift in clip 3, above the owner's 20 ms limit, so the drift question (D-497) should have appeared.
**Answer:** Applied from the owner's principles (a forecast must measure the right thing or say nothing), not asked: (1) Reading a matched clip's track by `source_index` is NOT part of this decision: it is step J2 of the plan, built separately, because the job's staged copies do not carry `source_index`. Until J2 lands the forecast still asks for the track by its own number. (2) A generated (empty) sound track has no file behind it and is counted from the clip's length. (3) Each measurement (a track's first and last packets, its decoded length) is remembered for the file as it stands (size and change time), so one check does not read or decode the same track twice. (4) A forecast that fails writes the full trace once for each different cause, then a one-line count.
**Rules out:** asking a file for a track number that belongs to the joined layout; a trace for every repeat of one cause; decoding the same track again for each offered answer.
**Where:** `predict_source_track` (generated tracks only), `predict_sound_ends_cached`, `predict_clip_section`, `log_forecast_failure` in `src/engine/remux_helper.py`; `tests/test_join_forecast_matched_tracks.py`.
**Refines:** D-496 and D-497 (the forecast's design is unchanged; it now reads the right track).
**Supersedes:** none.

**Issue:** [#724](https://github.com/MeedyaSuite/MeedyaMuxer/issues/724)
