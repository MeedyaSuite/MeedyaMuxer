# D-615 · The Fix Streaming Layout sheet is resizable, and four stale source-text tests follow the code

**Date:** 2026-12-29
**Status:** in force

**Question:** The full suite on build 112 had 4 failures (all passed on build 111). Were the tests stale or the code wrong?
**Answer:** Three tests were stale and one found a real gap:
- `test_b102_fixes` and `test_queued_lookup_tag`: stale. A layout fix saves no new file, so the saved path is only given when there is no layout note; a layout fix row has no Edit button (the real condition in `QueuePane.swift` now lists `.layoutFix` too, and a lookup row still has none). Tests updated to the new text.
- `test_resizable_sheets`: the sheet-finder wrongly counted the method call `LayoutFix.sheet(scan)` as a sheet (parser fixed to ignore a name followed by `.sheet(`). It also exposed a real gap: `LayoutFixSheet` was a fixed-size window. It now uses the shared `.resizableSheet(...)` with a remembered size (`layoutFix`), as D-136 requires, and is on the test's inventory.
- `test_user_guide`: the guide had a nested list (the "Sometimes the track stays uncompressed" cases). The app's guide cannot show nested bullets, so the nine cases are now top-level bullets. No wording changed.
**Rules out:** a sheet that stays a fixed size; nested bullets in the guide.
**Where:** `src/apple/LayoutFixSheet.swift`, `docs/USER_GUIDE.md`, `tests/test_b102_fixes.py`, `tests/test_queued_lookup_tag.py`, `tests/test_resizable_sheets.py`.
**Refines:** D-136, D-596.
**Supersedes:** none.
