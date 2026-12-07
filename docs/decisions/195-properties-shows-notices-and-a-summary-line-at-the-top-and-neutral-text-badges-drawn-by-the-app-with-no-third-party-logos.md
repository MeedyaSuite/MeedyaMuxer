# D-195 · Notices and a summary line at the top; neutral text badges drawn by the app, no third-party logos

**Date:** 2026-12-06
**Status:** in force

**Question:** how are format badges (HDR, Atmos and so on) and warnings shown? (#349)
**Answer:** A summary line and notices (things worth knowing, such as a failed source or a check that found a problem) sit at the top. Badges are plain text drawn by the app (`FormatBadge`), never a third-party logo or image. Tag text from the file is always shown as plain text. This applies the #344 recommendation to Properties only.
**Rules out:** third-party logos or trademarked artwork; tag text treated as markup or links.
**Where:** `src/FormatBadge.swift`, `PropertiesBody` in `src/PropertiesView.swift`; `tests/test_properties_view.py`.
**Supersedes:** none

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
