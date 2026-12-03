# D-085 · A trimmed first clip keeps its recording date and place as the file states them

**Date:** 2026-12-01
**Status:** in force

**Question:** when a joined or trimmed video starts later than its first clip's own start, should the recording date and place the file carries be recomputed or dropped, or kept as they are? (P19, #72.)
**Answer:** applied from the owner's standing principles, not asked: kept as the file states them. A recording date and place tell when and where the whole clip began, and the app cannot know a better value, so recomputing would invent data and dropping it would lose the only copy. The Run Log says what the kept date or place means (it tells when the whole clip began, not the chosen start).
**Rules out:** recomputing the date from the trim start, and dropping the date or place after a trim.
**Where:** `trimmed_detail_note` in `src/remux_helper.py`; tests `tests/test_lesser_findings.py`.
**Supersedes:** nothing.

**Issue:** [#72](https://github.com/MeedyaSuite/MacRemuxHelper/issues/72), [#64](https://github.com/MeedyaSuite/MacRemuxHelper/issues/64)
