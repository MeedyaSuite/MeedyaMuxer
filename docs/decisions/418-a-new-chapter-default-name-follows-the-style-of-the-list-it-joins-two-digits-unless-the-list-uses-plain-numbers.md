# D-418 · A new chapter's default name follows the style of the list it joins: two digits unless the list uses plain numbers

**Date:** 2026-12-14
**Status:** in force

**Question:** New chapters are named "Chapter 02" (two digits), but a file's own chapters are often "Chapter 1", "Chapter 2". The owner saw "Chapter 02" sitting among them and suggested always using two digits. Always padding would still leave a mix in files that use plain numbers, and renaming the file's own chapters would change names the person did not touch.
**Answer:** Applied from the principles (never change what the person did not touch; keep a list looking consistent). The new name copies the style of the first generated "Chapter N" name already in the same list: plain numbers stay plain ("Chapter 2"), padded names stay padded ("Chapter 02"). With no such name in the list, the default stays two digits ("Chapter 01"). The "Name Chapter" fix uses the same rule. Two digits remains the default; the owner may still say they want padding forced.
**Rules out:** renaming a file's existing chapters to add zeros; forcing two digits into a list that uses plain numbers.
**Where:** `ChapterListRules.defaultName` in `src/ChapterModel.swift`; `newChapter` and the "name-it" fix in `src/ChapterEditor.swift`; `tests/chapter_session_check.swift`.
**Refines:** none.
**Supersedes:** none.

**Also decided (same date, same principles):** adding a chapter counts the list's generated names again by position, exactly as deleting one does (D-346): only in a plain list where every chapter has only generated names, each name keeping its own width. A list with a name the person wrote is left alone. Code: `ChapterListRules.renumbered`, `ChapterDocument.renumberGeneratedNames`, `add` in `src/ChapterEditor.swift`.
