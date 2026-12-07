# D-234 · Ordered chapter sets become editable in the chapter editor, and every chapter set has an editable title

**Date:** 2026-12-07
**Status:** in force

**Question:** The chapter editor marks a chapter set that is "ordered" (one that plays chosen pieces of the file in a set order, such as a songs-only version) as "Read-only" and will not let the person change it. The owner asked why, said it should be editable because MKVToolNix lets them edit it, and asked whether a chapter set can have a title of its own (Matroska calls this the edition name).
**Answer:** the owner decided on 7 December 2026: (1) an ordered chapter set must be editable in the chapter editor, as it is in MKVToolNix: its chapters, times, names and flags. This replaces the part of D-119 (point 2) and D-120 that kept ordered sets read-only "in this version". Segment links and chapter commands are not part of this decision and stay as D-119 says until decided separately. (2) Every chapter set can have a title, in several languages like chapter names, shown in the chapter list in place of "Chapter set N" and written back to the file. How an ordered set's play order is checked and previewed is planned with the editions work in #392; until that is built the read-only label stays and says it is waiting for that work.
**Rules out:** keeping ordered chapter sets read-only for ever; editing an ordered set so that it silently stops playing as intended (the checks and preview in #392 come with it); an editor that shows no way to name a chapter set.
**Where:** not built yet (planned in #392 with #390; the title field first checked against `names` in `src/ChapterModel.swift` and `EditionDisplay` in `src/chapters.py`, which already hold edition names).
**Supersedes:** D-119 (point 2, ordered chapters read-only) and D-120 (last sentence), in part.

**Issue:** [#392](https://github.com/MeedyaSuite/MacRemuxHelper/issues/392)
