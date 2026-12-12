# D-347 · The "chapter details would not be kept" box is skipped when only cosmetic items are lost

**Date:** 2026-12-12
**Status:** in force

**Question:** Pressing "Use These Chapters" on an MKV's chapters going into an MP4 shows the box "Some chapter details would not be kept" even when its only item is "Chapter IDs not kept", marked Cosmetic (a hidden number nothing visible uses). What should happen?
**Answer:** "Skip the box when only cosmetic items are lost." If every item that would be left out is cosmetic, the chapters are used without the extra box, and the items stay listed in the Checks area, which already shows them. The box still appears when any item is not cosmetic (chapter pictures, hidden or disabled chapters, nested chapters, a changed first-chapter start and so on).
**Rules out:** hiding a non-cosmetic loss; removing the items from the Checks area; changing which losses count as cosmetic without a new decision.
**Where:** chapter editor use-chapters path (`src/ChapterEditor.swift`, the dialog and `src/chapters.py` loss severity); build 84 package P15; GitHub #538.
**Refines:** [D-113](113-every-detail-is-listed-with-its-value-effect-and-severity-and-what-is-shown-is-exactly-what-is-approved.md) (the items stay listed in the Checks area; only the extra confirmation box is skipped when all are cosmetic).
**Supersedes:** none.
