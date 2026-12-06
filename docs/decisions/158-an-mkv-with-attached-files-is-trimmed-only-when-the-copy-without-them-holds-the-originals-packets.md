# D-158 · An MKV with attached files is trimmed only when the copy set aside without them holds the original's packets; otherwise the job stops with the reason

**Date:** 2026-12-06
**Status:** in force

**Question:** the attached files (fonts, pictures) of an MKV are taken off a copy before the cut and put back afterwards (D-154). The cut proves its packets against the file it is given, which is that copy, not the original. Does the "packets proven by hash against the source" claim then still hold?
**Answer:** Not by itself. Review of 6 December 2026 measured that MKVToolNix can rewrite packets (audio times rounded by a millisecond; other cases dropped units or regrouped sound). So before cutting, the app compares the copy with the ORIGINAL track by track: the same number of packets, the same sizes, flags and bytes (SHA-256), and times equal or within one millisecond tick (Matroska stores whole milliseconds). If anything else differs, the job stops with the reason and writes nothing. The free-space check runs before the copy is made. The earlier wording of D-154 and D-155 (proof "against the source") is true only with this check; this decision is the correction.
**Rules out:** cutting a rewritten copy and calling it proof against the original; a silent difference; making the copy without checking room.
**Where:** `src/trim_attachments.py` (`same_packets`), `cut_for_trim` in `src/remux_helper.py`; `tests/test_remux_trim.py` (`AttachedFilesTests`).
**Supersedes:** nothing (it qualifies D-154 and D-155, which are not edited).

**Issue:** [#322](https://github.com/MeedyaSuite/MacRemuxHelper/issues/322)
