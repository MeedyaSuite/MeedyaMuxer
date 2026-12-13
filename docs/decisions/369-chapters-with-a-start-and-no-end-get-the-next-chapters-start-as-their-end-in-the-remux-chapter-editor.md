# D-369 · In the remux chapter editor, chapters with a start and no end get the next chapter's start as their end

**Date:** 2026-12-12
**Status:** in force

**Question:** When a source file's chapters have start times but no end times, what should the chapter editor for a new remuxed file show and use?
**Answer:** Owner's words, 12 December 2026: "auto-define chapter end points, using the next chapters start points (no gap, no overlap, just match)". So in the editor opened for a new output file (the remux), each chapter with no end gets the next chapter's start as its end, at once on loading. Applied from the owner's principles, not asked, and listed for veto: (1) the last chapter is left as it is (no next chapter; D-056 keeps the last end unchanged); (2) sub-chapters match within their parent; (3) a chapter that already has an end keeps it, even if it leaves a gap (MKV may keep gaps, D-056); (4) editing a file in place does NOT change ends on loading, because nothing the person did not ask for is changed in their only copy.
**Rules out:** gaps or overlaps made by the filling; changing ends the file already has; changing the last chapter; filling ends in an in-place edit.
**Where:** not yet built; the chapter editor's load for a new output (`src/ChapterEditor.swift`, `src/chapters.py`); GitHub #549.
**Refines:** [D-056](056-chapter-gaps-in-mp4-and-mov.md).
**Supersedes:** none.
**Refined by:** [D-382](382-in-the-remux-chapter-editor-the-last-chapter-with-no-end-runs-to-the-end-of-the-file.md) (the last chapter now runs to the end of the file).
