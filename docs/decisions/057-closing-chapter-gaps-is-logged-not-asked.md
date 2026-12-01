# D-057 · Closing chapter gaps for MP4 and MOV is logged, not asked

**Date:** 2026-12-01
**Status:** in force

**Question:** MP4 and MOV cannot keep a gap between one chapter's end and the next chapter's start, so each chapter is stretched to the next. Should the app stop and ask first?
**Answer:** no: just log it. The job runs through and the Run Log records every change.
**Rules out:** a prompt, for any size of gap, before closing it. Names and start times are still not changed, and MKV keeps gaps.
**Where:** built (D-056); `src/remux_helper.py`.
**Supersedes:** nothing.

**Issue:** [#81](https://github.com/MeedyaSuite/MacRemuxHelper/issues/81)
