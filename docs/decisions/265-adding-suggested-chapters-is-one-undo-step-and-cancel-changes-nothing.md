# D-265 · Adding suggested chapters is one Undo step and Cancel changes nothing

**Date:** 2026-12-07
**Status:** in force

**Question:** How does adding a batch of suggested chapters behave with Undo, and what does Cancel do? (#294)
**Answer:** Adding the ticked rows is one Undo step ("Add 12 Suggested Chapters", through `ChapterSession.set(_:name:)`), so one Undo puts the list back as it was. Cancel closes the sheet and changes nothing. Applied from the owner's principle "when unsure change nothing" and the existing whole-document Undo steps; not asked.
**Rules out:** one Undo step per added chapter; Cancel leaving a half-applied list.
**Where:** not built yet (the sheet, package S5 of #294). `chapter_suggest.add_to_document` changes a document in one call, so the app can set it as one step.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
