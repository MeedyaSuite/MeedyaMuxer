# D-197 · Long lines in the Properties text views wrap under the value by default, or scroll sideways by choice

**Date:** 2026-12-07
**Status:** in force

**Question:** a long line in the MediaInfo, FFprobe or Measurements view was cut off at the right edge, so values such as the Dolby Vision HDR format or the encoder settings could not be read. What should the view do? (#349; the owner's screenshot of build 71)
**Answer:** Wrap by default. A line longer than the window breaks at spaces first (which includes the ` / ` in encoder settings), at the window's edge when a word has no break, and each continuation line starts under the value column (after the colon), never under the label. A choice, **Long lines in the Properties text views**, can instead be **Scroll sideways** (no wrapping, a horizontal scroll bar). It is in Settings (General) and beside the View switch of the Properties tab, and both change one stored setting. Only the display wraps: the text, Find, Copy Report and Save keep each tool's own lines. In the grouped view a long value wraps in its row and is shown in full (the 400-character cut and its Show all button are gone).
**Rules out:** clipping a long line; wrapping under the label; wrapping the copied or saved text; two separate settings for one choice.
**Where:** `src/PropertiesTextView.swift` (`PropertiesLongLines`, `PropertiesText`, `PropertiesTextView`), `PropertiesControls` and `FactRow` in `src/PropertiesView.swift`, the Settings choice in `src/MacRemuxHelperApp.swift`; `tests/properties_text_check.swift` and `WrappedText` in `tests/test_properties_view.py`.
**Supersedes:** none.

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
