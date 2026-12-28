# D-602 · After the re-order the description number of every sample is compared, and a file over the sample limit says so even when it is already web-optimised

**Date:** 2026-12-28
**Status:** in force

**Question:** Two things were left undone by D-601. (1) Should the `stsc` table (which says which chunk holds how many samples and which sample description they use) be compared after the web-optimised re-order? (2) When a file has more than 12 million samples it is not re-ordered, and the Run Log said so only when the file was rewritten; a file whose index was already in front ended as "already" with no line, so D-597's "the log now says so" was not fully true.
**Answer:** (1) The `stsc` table itself is not compared, because the re-order legitimately regroups samples into other chunks. What it means is compared: for every track the table and the chunk count are expanded to the description number each sample uses (equal neighbours joined, so memory stays small even for millions of samples) and one hash of that is checked before and after. A changed description number for any sample makes the check refuse and nothing is changed. (2) When the index is already in front and the tracks could not be judged or re-ordered (including more than 12 million samples), the Run Log now says "The data of the tracks was left in its old order: <reason>." A file in playing order stays silent. The separate repair/scan status `layout_state` named in the request does not exist in this branch's source, so nothing was changed there.
**Rules out:** comparing the raw `stsc` rows after a re-order; letting a sample change its sample description unnoticed; an "already" result that hides that the tracks were not re-ordered.
**Where:** `_description_digest` and `_digest_tracks` in `src/engine/mp4_edits.py` (used by `_check_fast_start` and `verify_media_boxes`); `say_old_order` in `src/engine/web_optimised.py`; tests in `tests/test_mp4_layout_description_and_limit.py`.
**Refines:** D-601, D-597.
**Refined by:** D-604.
**Supersedes:** none.

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
