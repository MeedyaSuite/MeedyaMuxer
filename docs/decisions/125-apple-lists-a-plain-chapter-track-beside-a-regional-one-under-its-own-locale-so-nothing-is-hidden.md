# D-125 · Apple's reader finds a plain chapter track beside a regional one by its own locale, so nothing is hidden

**Date:** 2026-12-03
**Status:** in force

**Question:** D-124 recorded a measured limit: a plain `en` chapter track beside an `en-US` track is hidden behind the `en-US` track in Apple's reader. Does that hold? (#270)
**Answer:** no. It was a fault in the measuring program, found by a regression in the test that used it on the same day. The program printed the first item of each chapter group. A group that Apple builds for a bare language (`en`) holds the title of every track of that language, one item for each, and each item carries its own locale (measured: the `en` group holds `en-US` "Color" and `en` "Colour"). A reader that picks the item whose locale is the one asked for gets the plain track's names; only the first item is the regional track's. So a plain track beside a regional one is fully reachable in Apple's reader, the same as two regional tracks (`en-GB`, `en-ZA`). The extra bare-language entry that the owner accepted in D-124 remains. The measuring program (`tools/chapterlocales.swift`) now picks the title by locale. The `chapter-language-detail` item for this case is removed; the item for WebM, MP3, FLAC and Ogg stays. The same correction applies to the statement in the plan (section 1.7) that Apple's `en` entry "shows the en-ZA names".
**Rules out:** listing a plain track beside a regional one as partly hidden; measuring Apple's reader from the first item of a group.
**Where:** `tools/chapterlocales.swift`, `src/chapters.py` (`losses_for`), tests `tests/test_chapters_save_mp4.py` (`test_apple_finds_a_plain_track_beside_a_regional_one`), `tests/test_chapters_model.py`.
**Supersedes:** nothing in whole; it corrects one sentence of D-124 (D-124 carries a "Superseded in part by" note).

**Issue:** [#270](https://github.com/MeedyaSuite/MacRemuxHelper/issues/270)
