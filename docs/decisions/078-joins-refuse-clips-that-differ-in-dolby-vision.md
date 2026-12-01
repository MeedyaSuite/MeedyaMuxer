# D-078 · A join refuses clips that differ in Dolby Vision

**Date:** 2026-12-01
**Status:** in force

**Question:** what should a join do with clips of which some have Dolby Vision and some do not, or whose Dolby Vision settings (profile, level, compatibility ID) differ?
**Answer:** applied from the owner's keep-safe principle (when unsure, change nothing), not asked: the join stops before anything is written and says which clips differ and how. A joined file declares one Dolby Vision setting; with mixed clips only some pictures carry the data it promises, and a Dolby Vision television could handle the others wrongly (found in the review of D-077; measured as 100 of 188 pictures carrying data in one order and 88 in the other).
**Rules out:** accepting such a join silently, and picking one clip's setting for the whole file.
**Where:** `refuse_mixed_dolby_vision` in `read_join_inputs` in `src/remux_helper.py`; tests `tests/test_dolby_vision_mix.py`; the guide's Joining topic.
**Supersedes:** nothing.

**Issue:** [#172](https://github.com/MeedyaSuite/MacRemuxHelper/issues/172)
