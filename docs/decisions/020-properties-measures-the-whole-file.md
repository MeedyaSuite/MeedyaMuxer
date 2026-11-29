# D-020 · The Properties tab measures the whole file

**Date:** 2026-11-29
**Status:** in force

**Question:** should Properties show figures measured across the whole file, when, and which?
**Answer:** yes, automatically after the usual report, without playing the file, with toggles. Minimum, average and maximum bit rate per video and audio track, plus structure and timing, Dolby settings over time, loudness and peaks, and a deep picture check. The assistant chose: both 1 and 10 second stretches are shown; only the quick scan is on by default; the two measurements that decode are off until ticked.
**Rules out:** relying on values read from the start of a file for these figures; changing the file.
**Where:** `src/media_analysis.py` and the Properties tab in `src/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.

**Issue:** [#50](https://github.com/MeedyaSuite/MacRemuxHelper/issues/50)
