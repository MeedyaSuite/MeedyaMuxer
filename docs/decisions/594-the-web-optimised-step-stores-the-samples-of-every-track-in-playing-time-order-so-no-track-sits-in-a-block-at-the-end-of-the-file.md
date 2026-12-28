# D-594 · The web-optimised step stores the samples of every track in playing-time order, so no track sits in a block at the end of the file

**Date:** 2026-12-28
**Status:** in force

**Question:** D-116 and D-122 put the index first, but text subtitles, CEA captions and chapter data written by our own steps (`position_timed_text`, `caption_tracks.attach`, the chapter writer) sit in blocks at the very end of the file, up to gigabytes from the picture. A streaming player (Plex on Apple TV) jumps there and back at nearly every line and stalls (measured: the same 100 s clip took 168 requests and 5.5 s read through a 100 Mbit/s, 20 ms test server, against 1 request and 1.7 s when stored in time order; the owner's log shows 96-byte reads from the last 5.4 MB of an 862 MB file). Should the web-optimised step also fix that?
**Answer:** Yes, applied from the owner's report and the principle "get it right first time" (not asked). When a file is rewritten for the web-optimised layout and a track's data lies more than 8 MiB from the picture chunk that plays at the same time, or more than 1 MiB of empty boxes or unreferenced media data sits after the picture, the rewrite stores the samples of ALL tracks in playing-time order: one block per track for each second of media time, sorted by start time, in a single media box, dropping the empty boxes. Only the places and grouping of chunks change; sample sizes, times, edit lists and every other box are kept, and the check compares every track's sample bytes before and after. `already_web_optimised` no longer says "already done" for such a file, so editing an old badly laid-out file with the setting on fixes it. A failed check keeps the previous file and the Run Log says so. Files this code cannot judge (unusual tables, more than 12 million samples, data outside the media boxes) keep the old box-by-box move.
**Rules out:** leaving a track's data as one block at the end of a web-optimised file; treating "index first" alone as web-optimised.
**Where:** `layout_problem`, `_write_time_ordered` and `already_web_optimised` in `src/engine/mp4_edits.py`; the gate in `src/engine/chapter_save.py`; the sample check in `verify_media_boxes` (`src/engine/library_metadata.py`); tests in `tests/test_mp4_layout_interleave.py`.
**Refines:** D-116 and D-122 (what "web-optimised" means), by back-pointer only.
**Supersedes:** none.

**Refined by:** D-596 (the same layout applied to existing files by the Fix streaming layout action)

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
