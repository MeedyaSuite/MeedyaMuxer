# D-264 · Suggested chapters are a proposed list: nothing changes until the person adds them, and nothing reaches the file until Save

**Date:** 2026-12-07
**Status:** in force

**Question:** When the chapter editor suggests chapters from the picture, black pictures or silence, may it put them straight into the file? (#294)
**Answer:** No. Suggestions are a list the person looks at and ticks. Nothing is added to the editing list until they press Add, and nothing reaches the file until Save, through the existing staged-copy save with its read-back checks and loss list (D-119). This is the same "suggest and confirm" as D-017 and "never automatically" as D-133. Applied from those decisions and the owner's principles on 7 December 2026 (planned in #294); not asked.
**Rules out:** adding suggestions without the person seeing them; writing to the file before Save.
**Where:** worker half built (`src/chapter_suggest.py` only returns a list; `suggest_job` with `action: add` changes only the document it was given); the sheet is package S5 of #294, not built yet.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
