# D-049 · Picture shape changes: longest-running shape in MKV by default, kept in the stream for MP4 and MOV

**Date:** 2026-12-01
**Status:** in force

**Question:** which picture shape should an MKV declare when a recording changes shape?
**Answer:** for MKV the longest-running shape by default; the user can look at the shapes and times and choose another for a job, and can set their own default among the three offered (longest-running, first part, ask for each file) in Settings. For MP4 and MOV the change is kept in the video data so that compatible players follow it, as the standard intends.
**Rules out:** one fixed MKV rule with no override, and forcing one shape on MP4 or MOV.
**Where:** not complete; see the plan in `docs/plans/`.
**Supersedes:** nothing.

**Issue:** [#71](https://github.com/MeedyaSuite/MacRemuxHelper/issues/71)

**Superseded in part by:** D-087

**Refined by:** D-512
