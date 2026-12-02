# D-091 · The Run Log names a moved first chapter only when it moved by more than a tenth of a second

**Date:** 2026-12-02
**Status:** in force

**Question:** D-090 says the Run Log names the first chapter and its old start whenever an MP4 or MOV remux moves it to zero. The code and the guide say so only when the chapter started more than 0.1 s in. Which is meant? (#127, found by the review in #185.)
**Answer:** applied from the owner's principle "when unsure change nothing but report", and from what the code and the guide already do, not asked. The first chapter is always moved to the start, because MP4 and MOV cannot begin a chapter later. The Run Log names the chapter and its old start only when that start was more than 0.1 s in. A smaller move is not said, because it is the usual size of a rounding or a start-up offset and would fill the log with notes nobody needs. Nothing else in D-090 changes: no job is stopped for a late first chapter, and no chapter is added.
**Rules out:** a note in the Run Log for every moved first chapter, however small; stopping the job for a late first chapter.
**Where:** `remux` in `src/remux_helper.py` (`first_chapter_moved`); `tests/test_triage_fixes.py`; the guide's "Chapters" section.
**Supersedes:** D-090 in part (its sentence that the Run Log always names the moved chapter).

**Issue:** [#127](https://github.com/MeedyaSuite/MacRemuxHelper/issues/127), [#197](https://github.com/MeedyaSuite/MacRemuxHelper/issues/197)
