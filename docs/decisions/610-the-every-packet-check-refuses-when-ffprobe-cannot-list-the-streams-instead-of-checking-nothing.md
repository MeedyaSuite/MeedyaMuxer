# D-610 · The "every packet" check refuses when ffprobe cannot list the streams, instead of checking nothing

**Date:** 2026-12-28
**Status:** in force

**Question:** After a chapter save the app compares every picture, sound and subtitle packet of the working copy with the original. It first asks ffprobe (the media inspector) which streams the file has, so that a file with only uncompressed (PCM) sound can skip the packet listing (D-608). If ffprobe crashed or failed it printed nothing or `{ }`, which the code read as "no streams", so nothing was listed, both sides got the hash of nothing and always "matched": a damaged working copy could replace the original (the original goes to the Trash). It affected every file type that uses the check (MKV, MP4, MOV, sound files). What should the check do when ffprobe fails?
**Answer:** Run the full FFmpeg check whenever ffprobe failed (any non-zero exit, whatever it printed), printed something unreadable, or listed no streams at all. FFmpeg then refuses honestly if it cannot read the file either. Only when ffprobe worked and listed streams that are all PCM sound (or hidden chapter pictures) is the packet listing skipped, and the whole-sound hash of each PCM stream still runs (D-608 unchanged). Decided from the owner's standing principle that a check that cannot be done must refuse, never pass. Other places that turn a failed tool into "nothing to check" were looked for: the chapter and sound-file readers in `chapter_save.py` and `packet_hashes` in `remux_helper.py` already raise on a non-zero exit, so none needed changing.
**Rules out:** treating a failed or empty stream list as "nothing to check"; a damaged copy replacing the original because a tool failed.
**Where:** `packet_digest` in `src/engine/chapter_save.py`; tests in `tests/test_packet_digest_probe_failure.py`.
**Refines:** D-608.
**Supersedes:** none.

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
