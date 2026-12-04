# D-136 · The chapter editor and the other sheets can be resized and remember their size

**Date:** 2026-12-04
**Status:** in force

**Question:** Should the chapter editor and the app's other sub-windows (sheets) be resizable? (owner request, 4 December 2026: the chapter editor is useful but cramped and its window cannot be resized, which matters on large and high-resolution displays)
**Answer:** Yes. Every sheet that holds content (the chapter editor, its Additional Modifications and Generate sheet, the black-bar before-and-after sheet, the trim player, and a file's options sheet) uses one shared modifier, `.resizableSheet(...)` in `src/ResizableSheet.swift`. It gives the sheet a flexible frame, makes its window resizable, remembers the size under a name of its own (`sheetSize.<name>` in the app's settings), opens at the remembered size or at a sensible default, and never opens larger than the visible screen. The smallest size is at least the size the sheet had before, except that it gives way on a screen too small to hold it. The chapter editor opens at about 80% of the visible screen (at most 2000 by 1300 points, not below 1100 by 760) and its tree, details, player and checks sit in split views that grow with the window and can be dragged. Alerts, the language-tag popover, file panels and the Settings window cannot or should not be resized and stay as they are; `tests/test_resizable_sheets.py` lists each with its reason, so a new sheet cannot silently stay a fixed size. A person has not yet resized any of them (click-through issue in the tracker).
**Rules out:** a fixed width or height on a sheet; a sheet that remembers nothing; an opening size larger than the screen; a new sheet that is neither resizable nor on the exceptions list.
**Where:** `src/ResizableSheet.swift`; `src/ChapterEditor.swift`, `src/ChapterPictures.swift`, `src/TrimPlayer.swift`, `src/MacRemuxHelperApp.swift`; `tests/test_resizable_sheets.py`, `tests/sheet_size_check.swift`; `docs/plans/run-plan.md` (click-through); `docs/USER_GUIDE.md`.
**Supersedes:** nothing.
**Superseded in part by:** D-139 (the chapter editor's opening-size cap only)
