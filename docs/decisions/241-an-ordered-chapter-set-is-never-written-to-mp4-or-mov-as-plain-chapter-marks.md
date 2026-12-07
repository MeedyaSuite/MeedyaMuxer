# D-241 · An ordered chapter set is never written to MP4 or MOV as plain chapter marks

**Date:** 2026-12-07
**Status:** in force

**Question:** MP4 and MOV hold one plain list of chapter marks and cannot play parts of a file in a set order. What happens to an ordered chapter set such as "Songs Only" when the output is MP4 or MOV? (#392)
**Answer:** applied from D-113 and D-120 ("never a silent flatten"). An ordered set is never written as plain marks, because its ranges would then look like ordinary chapters and the order it plays in would be lost without a word. The next set that is not ordered is used instead, and the ordered one is listed as left out. Which of the other sets is chosen (the first or the default) is not decided here and waits for the owner.
**Rules out:** writing an ordered set's ranges to MP4 or MOV as plain chapter marks; leaving it out without saying so.
**Where:** not built yet (`plain_list` in `src/chapters.py` and `src/loss_items.py`, a later package of #392).
**Supersedes:** nothing.

**Issue:** [#392](https://github.com/MeedyaSuite/MacRemuxHelper/issues/392)
