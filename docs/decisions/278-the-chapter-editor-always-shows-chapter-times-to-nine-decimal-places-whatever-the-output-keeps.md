# D-278 · The chapter editor always shows chapter times to nine decimal places, whatever the output keeps

**Date:** 2026-12-07
**Status:** in force

**Question:** D-235 made the editor show a time the way the chosen output will hold it (three decimal places for MP3, FLAC and Ogg), with a setting to show nine places instead. Should the display follow the output? (#390)
**Answer:** the owner said in chat on 7 December 2026 that the editor must always show times as 00:00:00.000000000 (nine decimal places), whatever the output format, as MKVToolNix does. Rounding to what the output format keeps happens only when a file is saved, remuxed or joined, as D-235 and D-236 say. The note under a Start or End box ("MP3 files keep thousandths of a second, so this is saved as 0:00:41.175 (exactly 0:00:41.174500000)") stays, because it says what the chosen output will store. The setting "Always show chapter times to nine decimal places" is removed, since it would do nothing.
**Rules out:** showing fewer than nine places in the list, the Start and End boxes, the file length, the Plays at column, the player's readout or the Join boxes; a switch that changes the number of places shown.
**Where:** `src/ChapterModel.swift` (`ChapterClock.shown`), `src/ChapterEditor.swift`, `src/ChapterPlayer.swift`, `src/EditionFilterSheet.swift`, `src/MacRemuxHelperApp.swift` (Settings, Chapters), `docs/USER_GUIDE.md` (Chapter time precision).
**Supersedes:** D-235, in part (point 2, the number of places shown, and its setting). Everything else in D-235 stands.

**Issue:** [#390](https://github.com/MeedyaSuite/MacRemuxHelper/issues/390)
