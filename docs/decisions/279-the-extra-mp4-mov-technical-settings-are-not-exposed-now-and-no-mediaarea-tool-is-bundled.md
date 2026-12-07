# D-279 · The extra MP4/MOV technical settings are not exposed now, and no MediaArea tool is bundled

**Date:** 2026-12-07
**Status:** in force

**Question:** should MeedyaMuxer bundle MOV MetaEdit, or any other MediaArea tool, and should it expose the extra technical settings that MOV MetaEdit can edit (audio channel labels, timecode start, field order, gamma, clean picture area, Ad-ID, and WAV broadcast details)?
**Answer:** not now. Opus research on 7 December 2026 found no new tool worth bundling. MediaInfo is already bundled (D-190, D-192); MKVToolNix is covered by D-059 and D-106; signing by D-095; FFmpeg is the person's own install and is not bundled (D-200); D-080 and D-044 apply. MOV MetaEdit (MIT licence, ZenLib zlib) edits technical settings in place only (pixel shape, clean aperture `clap`/`tapt`, field order `fiel`, gamma, colour, HDR brightness, channel layout `chan`, timecode track, language, Ad-ID), not iTunes or keyed tags. Its official command-line build is Intel-only, and it cannot save when there is no free space before the media data (`mdat`); its rewrite is "Not yet implemented". Our own writer in `src/library_metadata.py` and `src/recording_details.py` already writes `ilst`, `keys`/`mdta`, `udta`, `elng`, `mdcv`/`clli` and `pasp`. The other MediaArea tools (MediaConch, QCTools, RAWcooked, DVAnalyzer, dvrescue, AVI MetaEdit, mkvnote) are skipped; BWF MetaEdit is skipped for now. The owner chose "not now" for exposing the extra settings: do nothing until a feature needs them. If wanted later, add them to our own writer (about 1-2 days, WAV 1-2 more), using MOV MetaEdit's MIT code only as a reference. For the other MeedyaSuite apps the path is D-242 (the writer moves into MeedyaSuite-core later), not a shared bundled program.
**Rules out:** bundling MOV MetaEdit or any other MediaArea tool now; exposing channel labels, timecode start, field order, gamma, clean picture area, Ad-ID or WAV broadcast details now; a shared bundled program for the other MeedyaSuite apps.
**Where:** nothing is implemented; the deferral is tracked in #441.
**Supersedes:** none.

**Issue:** [#441](https://github.com/MeedyaSuite/MacRemuxHelper/issues/441)
