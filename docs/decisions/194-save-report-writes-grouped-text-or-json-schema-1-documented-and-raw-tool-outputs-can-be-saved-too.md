# D-194 · Save Report writes grouped text or JSON (schema 1, documented); raw tool outputs can be saved too

**Date:** 2026-12-06
**Status:** in force

**Question:** what can be saved from Properties? (#349)
**Answer:** Save Report offers grouped text or JSON (schema 1, described in `docs/properties-json.md`), following the level shown. Copy Report copies the same text. In a raw view, Save writes that tool's own output unchanged. A newer schema than the app knows is refused rather than guessed.
**Rules out:** an undocumented export format; saving only what is on screen.
**Where:** `PropertiesModel.reportText`, `jsonExport`; `PropertiesExport` in `src/PropertiesReading.swift`; `docs/properties-json.md`.
**Supersedes:** none

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
