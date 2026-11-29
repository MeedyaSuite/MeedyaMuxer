# D-005 · Convert towards the majority audio format and warn before converting lossy audio

**Date:** 2026-11-29
**Status:** in force

**Question:** which format should mismatched audio be converted to?
**Answer:** the format used in the largest amount of content, converting lossless sources to it. If a source that would need converting is not lossless, give the user the option to convert anyway.
**Rules out:** always recommending lossless PCM; converting lossy audio without saying so.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes in part:** D-002 (the recommended conversion choice)

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
