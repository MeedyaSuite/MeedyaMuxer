# D-346 · Deleting a chapter in a plain list lets the next chapter start earlier and keeps generated names in order

**Date:** 2026-12-12
**Status:** in force

**Question:** After deleting a suggested first chapter (a 1.5 s fade-in), chapter 2 should start earlier and the names should stay in order. Where should the rule apply?
**Answer:** "Every delete in plain chapter lists." When a chapter is deleted in the chapter editor, the next chapter's start moves back to the deleted chapter's start, so no gap is left; if the last chapter is deleted, the one before it runs on to the end. Chapters whose names are exactly "Chapter" plus a number are renumbered so they stay in order, and only if every chapter in that list uses that pattern; a name the person wrote is never changed. It is one Undo step with the delete. Ordered and linked chapter sets are not changed by this rule. The Suggest Chapters sheet is unchanged (ticks decide what is added, and the names follow the chosen rows).
**Rules out:** changing any name that is not exactly "Chapter N"; a gap left after a delete in a plain list; applying it to ordered or linked sets; doing it as more than one Undo step.
**Where:** chapter editor session and list (`src/ChapterEditor.swift`, `src/ChapterModel.swift`), build 84 package P14; GitHub #538.
**Supersedes:** none.
