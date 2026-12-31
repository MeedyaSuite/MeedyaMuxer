# D-630 · Downmixes carry Dolby Surround / Pro Logic by default, and it is a setting

**Date:** 2026-12-31
**Status:** in force
**Question:** How should a Dolby Surround / Pro Logic mix be offered when surround sound is downmixed?
**Answer:** the owner: "configurable, but the default should be to apply Dolby Surround/ProLogic to any supported downmix, not just downmix to stereo".
Keeping speakers is still the default for differing layouts (D-016); this is about what a downmix does when one happens.
**Rules out:** offering it only as an opt-in extra; limiting it to stereo output; removing the plain downmix.
**Supersedes:** nothing.
**Where:** `src/engine/downmix.py`; `speaker_filter`, `companion_parameters` and the join functions in `src/engine/remux_helper.py`; Settings, Edit Options and the Join window; tests `tests/test_downmix.py`, `tests/test_downmix_join.py`. Not yet reviewed.
**Issue:** #793
