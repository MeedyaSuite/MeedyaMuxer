# D-124 · MP4, M4A and MOV chapter tracks get an `elng` box only when their tag says more than its three-letter code

**Date:** 2026-12-03
**Status:** in force

**Question:** Should the chapter editor write the QuickTime extended-language box (`elng`, holding the full language tag) on MP4, M4A and MOV chapter tracks, which D-121 point 4 ruled out because Apple's reader then lists a track under two locales? (Q-B1, #269, #270)
**Answer:** yes, in one case only. Owner decision of 3 December 2026. A chapter track gets an `elng` box with the full tag when the tag says more than its three-letter code does: it has a region, script or variant (`en-ZA`, `zh-Hant-TW`, `es-419`), or its language has no ISO 639-2 code of its own (`yue`, `sh`). A plain tag (`en`, `fr`, `und`) gets none, so most files look exactly as before. The `mdhd` field gets the most compatible three-letter code (D-123 rule: `eng` for `en-ZA`, `zho` for `zh-Hant-TW` and `yue`, `und` for `sh`). The owner accepted Apple's one extra entry, the bare language, for these files. Two tracks of one language with different regions (`en-GB` and `en-ZA`) are now both kept and both reach Apple's reader (measured 3 December 2026, each with its own names); only tags equal after the case convention are duplicates. The file's own `elng` is read back, so files written by other programs show their full tag. Measured limit, listed as a `chapter-language-detail` item: a plain `en` track beside an `en-US` track is kept in the file, but Apple lists `en` as an alias of the `en-US` track and shows that track's names under it, so the plain track's names are not shown separately. Where a format cannot hold the tag at all (WebM keeps only the three-letter code; MP3, FLAC and Ogg chapter names carry no language), the loss is one `chapter-language-detail` item for each tag.
**Rules out:** never writing `elng` (D-121 point 4 for this case); writing `elng` on every chapter track; dropping the second of two regional variants of one language.
**Where:** `src/chapter_mp4.py` (`elng_box`), `src/chapter_files.py` (`mp4_chapter_tracks`), `src/chapters.py` (`says_more`, `plain_languages`, `losses_for`), `src/loss_items.py` (kind `chapter-language-detail`), tests `tests/test_chapters_save_mp4.py` (Apple's reader), `tests/test_chapters_model.py`.
**Supersedes:** nothing in whole; it replaces point 4 of D-121 for this case only (D-121 carries a "Superseded in part by" note).

**Issue:** [#270](https://github.com/MeedyaSuite/MacRemuxHelper/issues/270)

**Superseded in part by:** D-125 (its measured limit about a plain track beside a regional one was a measuring fault; nothing is hidden)
