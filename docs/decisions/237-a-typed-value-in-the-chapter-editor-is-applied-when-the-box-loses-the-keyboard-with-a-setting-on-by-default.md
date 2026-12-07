# D-237 · A typed value in the chapter editor is applied when the box loses the keyboard, with a setting that is on by default

**Date:** 2026-12-07
**Status:** in force

**Question:** In the chapter editor, a time typed in the Start or End box was only certain to be applied when the person pressed Return. Moving to another box, another marker or another chapter could lose the edit without a word. Should leaving the box apply it? (#393)
**Answer:** the owner decided on 7 December 2026: (1) leaving a typed box (clicking or tabbing away, choosing another chapter, closing the editor) applies the edit by default, through the same code as Return, so the two never differ. (2) A setting, Settings > Chapters, "Apply a typed time when you click or tab away", turns this off; it is on until changed. When off, only Return applies and moving away puts the old value back. (3) Escape cancels the edit and puts the old value back, whatever the setting. (4) A value that is not valid is not applied; the box keeps what was typed and shows the same message Return shows. (5) Each Start and End box belongs to one chapter, so an edit still waiting can only reach the chapter it was typed for. The helper is `TypedValueSetting` in `src/ChapterEditor.swift`, written so later typed boxes (for example nanosecond times, editions) can use it. The Join tab's Start and End boxes and the trim player have no Return-only box: the join boxes store what is typed as it is typed, and the trim player sets times with its buttons, so they needed no change.
**Rules out:** an edit lost silently on moving away by default; focus loss and Return applying through different code; applying a value that failed to parse; an edit landing on a different chapter than the one it was typed in.
**Where:** `ChapterTimeField` and `TypedValueSetting` in `src/ChapterEditor.swift`; the setting in `ChapterSettings` in `src/MacRemuxHelperApp.swift`; checks in `tests/test_typed_value_focus.py`. Not tried in the running app (no window was clicked).
**Supersedes:** nothing.

**Issue:** [#393](https://github.com/MeedyaSuite/MacRemuxHelper/issues/393)
