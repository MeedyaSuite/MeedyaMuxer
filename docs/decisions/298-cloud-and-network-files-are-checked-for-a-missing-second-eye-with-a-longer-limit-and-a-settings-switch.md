# D-298 · Cloud and network files are checked for a missing second eye, with a longer limit and a Settings switch

**Date:** 2026-12-08
**Status:** in force

**Question:** The check that reads a few short stretches of an MKV to see whether its second eye is really there (#478) skipped files on a cloud drive or a network disk, because reading parts of such a file can download all of it. Should it still skip them?
**Answer:** no, decided by the owner on 8 December 2026. The app reads the whole file for any remux anyway, and a skipped check leaves a one-eye file looking like real 3D. Such files are now read, with a longer time limit (300 seconds in all; the 512 MiB cap on each stretch is the same), and the Properties row says "Checked (this file is on a network or cloud drive, so reading it may have downloaded it)". If the limit is reached the answer is unknown: "the file took too long to read from the network or cloud drive". A Settings switch, "Check cloud and network files for a missing second eye", is on by default; when it is off such files are not read and the row says "switched off in Settings". The app still never reads a whole file by its own choice. Other reasons for "unknown" stay: a clip shorter than the stretches, no FFmpeg, an unreadable file, too little readable.
**Rules out:** skipping cloud or network files without the person's say; reading them with the short local limit; reading them silently.
**Where:** `sample_skip_reason`, `remote_reason`, `_sample_second_views` in `src/video_preservation.py`; environment key `MEEDYA_CHECK_REMOTE_SECOND_VIEWS` (the worker side of the switch); `tests/test_b78a_second_views.py`; `docs/USER_GUIDE.md`.
**Supersedes:** none.
**Refines:** none (this changes only the skip rule of #478, which had no decision of its own; D-296 is not touched).

**Refined by:** D-596 (the cloud check is reused by Fix streaming layout to skip cloud files, not to read them)

**Issue:** [#478](https://github.com/MeedyaSuite/MacRemuxHelper/issues/478)
