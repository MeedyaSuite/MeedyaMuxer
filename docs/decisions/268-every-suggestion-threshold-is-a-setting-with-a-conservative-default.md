# D-268 · Every suggestion threshold is a setting with a conservative default

**Date:** 2026-12-07
**Status:** in force

**Question:** Are the thresholds for suggesting chapters (sensitivity, gaps, silence level and length, black length, lead-in) fixed or settings? (#294)
**Answer:** Every one is a setting with a conservative default, so that a bad list is short and easy to discard: sensitivity 0.40, gap between chapters 120 s for scene and black and 30 s for silence, silence quieter than -50 dB for at least 2.0 s, black at least 0.3 s, lead-in 0.25 s, weaker suggestions hidden. Applied from the principle "preferences become settings with the safe default"; not asked.
**Rules out:** a threshold that cannot be changed; defaults that fill the list with weak suggestions.
**Where:** `DEFAULTS` and `settings_from` in `src/chapter_suggest.py`; the Settings pages are package S5 of #294, not built yet.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
