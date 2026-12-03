# D-056 · MP4 and MOV chapter gaps are closed and reported

**Date:** 2026-12-01
**Status:** in force

**Question:** an MP4 or MOV file cannot hold a gap between one chapter and the next. What does a remux or join do when the source has one?
**Answer:** applied from D-032 and the owner's standing principles (a new run package brought forward, metadata plan F7), not asked. Each chapter before a gap ends where the next one starts, and the Run Log names each changed chapter, the length of the gap, and that MKV can keep it. Chapter names, starts, order, count and the last chapter's end are unchanged, and the new file is still checked against exactly that. The job is not stopped to ask: D-032's prompt is for details a format cannot keep, and here only a chapter's end moves to the next chapter's start, which is how every MP4 and MOV chapter list reads. The owner may ask for a prompt instead.
**Rules out:** failing a job only because of such a gap; changing a chapter without saying so in the Run Log; accepting any other difference in chapters; shortening a chapter that runs past the next one's start (still stops the job).
**Where:** `close_chapter_gaps` and `remux` in `src/remux_helper.py`; tests in `tests/test_container_faults.py` and `tests/test_joining.py`. Audio outputs and plain copies do not report it yet (#128); the overlap case is #126.
**Supersedes:** nothing.

**Issue:** [#81](https://github.com/MeedyaSuite/MacRemuxHelper/issues/81)
