# D-193 · Levels of detail Key facts / Standard / Everything replace Standard / Full; changing level never reads the file again

**Date:** 2026-12-06
**Status:** in force

**Question:** how much detail does Properties show, and does changing it cost a new read? (#349)
**Answer:** Three levels: Key facts, Standard (the default) and Everything. Every fact carries its level; changing the level, the search or the View only filters the model already held, so the file is not read again. Copy Report and Save Report follow the level shown.
**Rules out:** a second read when the level changes; the old Standard / Full switch.
**Where:** `PropertiesLevel` and `visible(level:search:show:)` in `src/PropertiesModel.swift`; level menu in `src/PropertiesView.swift`; `tests/properties_model_check.swift`.
**Supersedes:** none. It adds to the whole-file measurements decision and leaves it standing.

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
