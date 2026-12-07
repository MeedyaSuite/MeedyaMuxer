# D-266 · Suggestions go into the selected plain chapter set and keep what is there; Replace and a new set are choices; ordered and linked sets are never targets

**Date:** 2026-12-07
**Status:** in force

**Question:** Where do suggested chapters go, and what happens to chapters that are already there? (#294)
**Answer:** The default target is the chapter set selected in the editor, and existing chapters are kept. Replace (the sheet says how many would go), a new chapter set, and "inside the selected chapter as sub-chapters" are choices the person makes. An ordered set (D-234, D-238) is refused with a sentence that points to Generate Edition from Chapter Filter, and a linked, read-only set is refused with the D-119 reason. Applied from "change nothing the person did not ask for"; not asked.
**Rules out:** silently replacing chapters; adding detected points to an ordered set; writing into a linked set.
**Where:** `check_target` and `add_to_document` in `src/chapter_suggest.py`, tested in `tests/test_chapter_suggest.py`; the sheet is package S5, not built yet.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
