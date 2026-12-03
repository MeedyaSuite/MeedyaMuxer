# D-121 · MP4, M4A and MOV hold chapter names in several languages, as one chapter track for each language

**Date:** 2026-12-03
**Status:** in force

**Question:** May the chapter editor write chapter names in several languages into an MP4, M4A or MOV file, which D-119 left to a measurement (package C0)? (#227, #228, #229)
**Answer:** yes, from a measurement, applied from the principle "never lose a detail the format can hold" (D-113), not asked. Measured on 3 December 2026 on generated files with Apple's reader (AVFoundation `availableChapterLocales` and `chapterMetadataGroups`): a file with two chapter text tracks, each with its own language in its `mdhd` box and both named in the `chap` reference of the video track, is read as two chapter languages, each with its own names ("und" and "fr" in the test). FFmpeg 9.0.2 reads only one chapter track, the last one named in the `chap` reference. So: (1) the worker writes one chapter text track for each language, all with the same chapter times. (2) The track named last in the `chap` reference is the first (main) language, so that FFmpeg-based players show the main language. (3) A chapter with no name in one language gets its main-language name in that track, because Apple's reader expects every chapter in every track. (4) The language is written as the three-letter ISO 639-2 code in `mdhd`. A tag with a region or script (en-GB) is reduced to its language; two tags that reduce to the same code cannot both be held, and the second is left out and listed as a `chapter-languages` loss item. The `elng` box was measured too: Apple's reader then lists the track under two locales, so it is not written. (5) The Nero `chpl` box holds the main language only, and only up to 255 chapters; above that it is left out and the Run Log says so (measured: FFmpeg's own writer does the same and keeps all chapters in the text track). Names in other languages are still left out, and listed, for MP3, OGG, FLAC and where a track cannot hold them.
**Rules out:** dropping other-language chapter names from MP4, M4A and MOV without need; writing an `elng` box; a chapter track whose chapter count differs from the main track's.
**Where:** not built yet (package C4 of `docs/plans/chapter-editor-and-release-items.md`; measurements in its section 11).
**Supersedes:** nothing (the answer to the open language point that the chapter-editor scope record left for this measurement).

**Issue:** [#227](https://github.com/MeedyaSuite/MacRemuxHelper/issues/227)

**Superseded in part by:** D-124 (point 4 only, for tags that say more than their three-letter code: `elng` is then written)
