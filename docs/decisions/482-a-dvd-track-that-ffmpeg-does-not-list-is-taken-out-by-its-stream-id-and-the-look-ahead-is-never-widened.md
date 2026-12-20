# D-482 · A DVD track that FFmpeg does not list is taken out by its stream id, and the look-ahead is never widened

**Date:** 2026-12-20
**Status:** in force

**Question:** D-481 widened FFmpeg's look-ahead (up to one hour) so a track whose first packet comes late is listed. FFmpeg stops at whichever of the size or time limit comes first, a plain film is one piece, and it keeps everything it reads while looking ahead (gigabytes, three runs). How are late tracks found without that cost? (Applied from the owner's principles, not asked; found in the Opus re-check of the stage 4 fixes.)
**Answer:** FFmpeg lists the piece with its ordinary look-ahead. Every track our own copy saw (it notes each stream id and where it first appears) that FFmpeg did not list is copied out of the piece by its stream id, sector by sector, into a small side file of its own; that file lists at once, and goes into the MKV as a second input with its times kept in step (`-itsoffset`). The side files are removed again. Packet counts are checked per track; only a track that cannot be listed even alone refuses the save, in plain words. Subtitle languages use the stream-number field for the title's own picture shape (4:3, or wide with letterbox and pan-scan when the video allows them), padded zero fields are not trusted, and a title set that does not say its shape gets a note in the Run Log.
**Rules out:** `-probesize` or `-analyzeduration` widened for disc pieces; counting a padded zero field as a stream number.
**Where:** `stage_disc_piece` in `src/engine/remux_helper.py`; `subtitle_numbers` in `src/engine/disc_dvd.py`; `_dvd_entry` in `src/engine/disc_save.py`; tests `tests/test_disc_save.py` and `DvdTrackLayoutTests` in `tests/test_disc_save_media.py`.
**Supersedes:** D-481.
