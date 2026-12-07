# D-180 · The Settings window is one resizable size with a sidebar of every section, pages that scroll, and short notes with the detail behind an information button

**Date:** 2026-12-06
**Status:** in force

**Question:** how should the Settings window be laid out so that nothing is cut off and it does not jump in size? (#343)
**Answer:** One window for every section: it opens at 780 by 560 points, never changes size when the section changes, can be dragged larger or smaller (never below 680 by 440, never larger than the screen) and remembers its size through the shared sheet sizing (D-136). The sections are a sidebar list, so there is no overflow menu. Each page is a title and a grouped form that scrolls inside the window and wraps its text to the window's width. Each explanation is one short line; the full text stays in a popover opened by a small information button, so no information is removed. The guide button stays and the guide's Settings topic says all this. Settings names, stored keys and behaviour are unchanged; D-151's greyed-out finish choices with the reason are kept as they were. Applied from the owner's complaint of 6 December 2026 and D-136, not asked.
**Rules out:** a tab bar that hides tabs; a fixed width per page; long grey paragraphs on the page.
**Where:** `src/SettingsLayout.swift`, the settings views in `src/MacRemuxHelperApp.swift`, `src/OutputNameViews.swift`, `src/CatalogSettings.swift`; `tests/test_settings_layout.py`, `tests/settings_layout_check.swift`.
**Supersedes:** nothing (the fixed-size exception for Settings in `tests/test_resizable_sheets.py`, written under D-136, is replaced).

**Issue:** [#343](https://github.com/MeedyaSuite/MacRemuxHelper/issues/343)
