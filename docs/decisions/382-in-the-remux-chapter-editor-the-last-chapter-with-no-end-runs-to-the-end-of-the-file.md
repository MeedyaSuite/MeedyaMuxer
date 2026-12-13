# D-382 · In the remux chapter editor, the last chapter with no end runs to the end of the file

**Date:** 2026-12-13
**Status:** in force

**Question:** In the chapter editor opened for a new remuxed file, the last chapter of a source with start times but no end times had no end (D-369 left it alone). What should it show and use?
**Answer:** Owner's words, 13 December 2026, after seeing "Chapter 12" with End "None": "the final chapter didn't set an end marker timestamp ... we should set it to the timestamp of the very end of the film/file." So in the editor for a new output file, the last chapter (when it has no end) gets the file's length as its end, at once on loading, like the other filled ends. The last sub-chapter of a parent with no end takes its parent's end. A chapter that already has an end keeps it; a last chapter whose start is not before the file's end is left alone. Editing a file in place (Save…) still adds nothing.
**Rules out:** leaving the last chapter's end empty in a new remux; changing ends a file already has; filling ends in an in-place edit.
**Where:** `ChapterListRules.fillingEnds(_:lastEnd:)` and `filledEnds(in:fileEnd:)` in `src/ChapterModel.swift`, called from `ChapterSession.adopt` in `src/ChapterEditor.swift`; checks in `tests/chapter_session_check.swift`; guide paragraph on the remux chapter editor in `docs/USER_GUIDE.md`.
**Refines:** [D-369](369-chapters-with-a-start-and-no-end-get-the-next-chapters-start-as-their-end-in-the-remux-chapter-editor.md).
**Supersedes:** none.
