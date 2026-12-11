# D-340 · Adding suggested chapters moves only the clashing existing chapter ends back

**Date:** 2026-12-11
**Status:** in force

**Question:** When Add puts a suggested chapter inside an existing chapter that has a fixed end time, MP4, M4A and MOV files cannot be saved (the check `overlaps-next` is an error there; MKV only warns). What should Add do?
**Answer:** "Move the old end automatically": only the overlapping existing chapter's end moves back to the start of the new chapter, in the same single Undo step, in every format, and the sheet says before Add how many ends will move. No other chapter is touched.
**Rules out:** leaving a file that cannot be saved; deleting or skipping the new chapters; changing any chapter that does not clash.
**Where:** Suggest Chapters Add (build 83, #294); `docs/plans/build83-suggest-chapters.md`.
**Refines:** [D-266](266-suggestions-go-into-the-selected-plain-chapter-set-and-keep-what-is-there-replace-and-a-new-set-are-choices-ordered-and-linked-sets-are-never-targets.md).
**Supersedes:** none.
