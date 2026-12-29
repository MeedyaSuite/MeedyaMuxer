# D-607 · Fix Streaming Layout says "left in its old order" for a file whose data cannot be re-ordered, instead of "fine"

**Date:** 2026-12-28
**Status:** in force

**Question:** After the layout rewrite (D-594, D-602, D-604, D-605) some files keep their data in its old order on purpose: a MOV or MP4 whose uncompressed sound has been trimmed, a file over the unit limit, a file with a large unused part. The repair action judged such a file with the index in front as "fine", which is not true, and repair of it could report fixed or failed.
**Answer:** Applied from the owner's principle "never claim what was not checked" (a builder's reading, not a new owner answer). `layout_state` gives `not supported` with the words "left in its old order: <reason>" (the reason is the stable sentence, for example `TRIMMED_PCM_REASON`). A file with the index at the end is still offered the index move (the build 111 way) and counts as repaired when the index is in front afterwards. `layout_repair.repair` skips an index-first old-order file with the code `old order` and changes nothing.
**Rules out:** calling such a file "fine"; reporting it as fixed or failed.
**Where:** `layout_state`, `OLD_ORDER_PREFIX` in `src/engine/mp4_edits.py`; `_good_enough` and `_repair_claimed` in `src/engine/layout_repair.py`; tests in `tests/test_layout_state_old_order.py`.
**Refines:** D-596, D-605, D-606.
**Supersedes:** none.
