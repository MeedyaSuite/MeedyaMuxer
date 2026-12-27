# D-577 · A sound gap counts in the early lossless check only when it lies wholly inside the kept section

**Date:** 2026-12-27
**Status:** in force

**Question:** D-571 counted any gap that overlapped the kept part. When the kept part starts or ends inside a gap, the cut copy holds no gap, so the join works (it was made with the early check off) but was refused early (8 s clip, a 3 s dropout at about 3.8 to 6.9 s, PCM, MKV, trimmed 0 to 5 s or 6 to 8 s).
**Answer:** Applied from the owner's rule that the early check and the job must not disagree (D-566). A gap is counted only when it lies wholly inside the kept section (starts at or after the start and ends at or before the end). A trim that holds the whole gap is still refused.
**Rules out:** refusing early for a gap the kept part only touches at one end.
**Where:** `join_lossless_gap_line` in `src/engine/remux_helper.py`; `DropoutAtTheEdgeTests` in `tests/test_join_trimmed_gap.py`.
**Refines:** D-571.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#731](https://github.com/MeedyaSuite/MeedyaMuxer/issues/731)
