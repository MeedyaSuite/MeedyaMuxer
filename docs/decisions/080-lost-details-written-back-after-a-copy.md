# D-080 · Details a copy loses are written back after it, where the format can hold them

**Date:** 2026-12-01
**Status:** in force

**Question:** a regional language (en-GB), the start-up setting of AAC sound and some tags and marks were lost in some copies. Write them back, or ask the user to give them up?
**Answer:** applied from D-032 and D-044 (keep every detail; ask only when the format cannot hold it), not asked. Where the format has a place for the detail it is written after the copy and read back: regional languages in an `elng` box (MP4, MOV) or the language-IETF field (MKV); the AAC edit list and sample lengths set to the source's own start skip (1024) and played length; tags FFmpeg leaves out of an M4A made from another kind of file, as iTunes-style tags under their own names (the recording date also as the release date), and the "original" mark as the app's own track characteristic. No packet changes. Anything still missing is left to the user's agreement as before.
**Rules out:** dropping these details without saying so; rewriting the whole file to add them.
**Where:** `put_back_regional_languages`, `repair_aac_start_skips`, `write_back_m4a_details` in `src/remux_helper.py`; `write_aac_start_skips`, `write_mp4_tags` in `src/library_metadata.py`; tests `tests/test_write_back_details.py`.
**Supersedes:** nothing.

**Issue:** [#89](https://github.com/MeedyaSuite/MacRemuxHelper/issues/89)
