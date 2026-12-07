# D-211 · The language check accepts a stored three-letter code (eng, spa, fre) exactly as the saver does

**Date:** 2026-12-07
**Status:** in force

**Question:** The language box showed a red cross for `eng`, which MP4 always stores. Is `eng` valid?
**Answer:** Yes. The checker (`check_language_tag`) and the saver (`editor_language`) must agree, as D-123 point 5 says (a track and a chapter accept exactly the same tags). A three-letter ISO 639-2 code is valid and is shown with the name of its language; the saver already accepted it. This is a fault fix, not a new choice. A test checks that the two functions agree for a list of inputs.
**Rules out:** A red mark on a correct, unchanged stored value; the checker and the saver disagreeing.
**Where:** `check_language_tag` in `src/remux_helper.py`; `tests/test_lookup_quick_fixes.py`.
**Supersedes:** Nothing (it applies an earlier rule that the checker had broken).

**Issue:** [#374](https://github.com/MeedyaSuite/MacRemuxHelper/issues/374)
