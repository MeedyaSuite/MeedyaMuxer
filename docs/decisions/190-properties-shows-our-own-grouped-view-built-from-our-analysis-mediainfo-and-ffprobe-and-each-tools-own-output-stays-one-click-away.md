# D-190 · Properties shows our own grouped view; each tool's own output stays one click away

**Date:** 2026-12-06
**Status:** in force

**Question:** what should the Properties tab show: a tool's raw text, or one view the app builds? (#349)
**Answer:** Properties shows a grouped view the app builds from its own checks, MediaInfo and FFprobe, with sections for the file, each video, sound, subtitle and picture track, chapters and the whole-file measurements. The View switch shows each tool's own output unchanged (MediaInfo, FFprobe, the raw document). No source is hidden.
**Rules out:** showing only MediaInfo's text; dropping a tool's own output; third-party logos or images.
**Where:** `src/properties_model.py`, `src/PropertiesModel.swift`, `src/PropertiesView.swift`; `tests/test_properties_model.py`, `tests/test_properties_view.py`.
**Supersedes:** none. It adds to the whole-file measurements decision and leaves it standing.

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
