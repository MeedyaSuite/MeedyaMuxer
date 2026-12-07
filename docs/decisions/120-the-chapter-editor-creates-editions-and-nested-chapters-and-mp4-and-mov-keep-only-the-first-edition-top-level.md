# D-120 · The chapter editor creates editions and nested chapters; MP4 and MOV keep only the first edition's top-level chapters, and each thing left out is listed

**Date:** 2026-12-02
**Status:** in force

**Question:** Should the chapter editor let the person create several chapter lists in one file (editions) and chapters inside chapters (nested or sub-chapters), as MKVToolNix's own chapter editor does, and what happens to them in a format that cannot hold them? (#227, #229)
**Answer:** the owner decided on 2 December 2026: yes to both. The editor can create, edit, duplicate and remove editions and nested chapters, with the actions of the owner's MKVToolNix chapter editor screenshot (right-click menu: add edition or chapter before or after, add sub-chapter inside, generate sub-chapters at a regular step or count, duplicate, copy to another file's chapter list in the editor, remove, renumber sub-chapters, bulk changes, expand all and collapse all). MKV and WebM hold editions and nested chapters, written as Matroska chapter XML. MP4, M4A and MOV keep only the first edition and only its top-level chapters. Nested chapters and other editions are not written, and each is listed as a loss item before saving (never silent), using the loss-items model of D-113 (#229). A nested chapter's times must lie inside its parent's. This changes D-119 only in that ordinary editions and nesting are now creatable and editable; ordered chapters, segment links and chapter commands stay kept exactly and read-only (D-119 stands for them).
**Rules out:** an editor that edits only a flat list of chapters; writing nested chapters or extra editions into MP4, M4A or MOV in any approximated form; dropping any of them without a loss item; allowing a nested chapter outside its parent's times to be saved.
**Where:** not built yet (packages C1, C3, C4, C5 and C6 of `docs/plans/chapter-editor-and-release-items.md`, sections 6.1, 6.2, 6.5, 6.6 and 6.10).
**Supersedes:** nothing.
**Superseded in part by:** [D-234](234-ordered-chapter-sets-become-editable-in-the-chapter-editor-and-a-chapter-set-has-an-editable-title.md) (ordered chapter sets become editable).

**Issue:** [#227](https://github.com/MeedyaSuite/MacRemuxHelper/issues/227)
