# D-070 · Sound that plays several stretches is kept as it is: copied in MP4 and MOV, refused for MKV and joins

**Date:** 2026-12-01
**Status:** in force

**Question:** what does the app do with a file whose sound or subtitle track plays several separate stretches, or at another speed, while hiding no picture (some of the app's own MP4 and MOV joins are such files)?
**Answer:** applied from the owner's standing principles (never silently write wrong content; D-044), not asked. A copy with FFmpeg was measured writing more sound than the source plays (#160). Such a file is remuxed or copied into MP4 or MOV with the source's own edit lists, including a track at another speed. MKV and WebM, joins, and adding or converting sound or subtitles are refused with the reason. A join that writes such a file says what that rules out.
**Rules out:** writing sound a source does not play; treating such a file as ordinary because it hides no picture.
**Narrows:** point (5) of the record on files that hide pictures (sixty-eighth), which treated every file that hides nothing as before: that now holds only where no track other than video plays several stretches or another speed.
**Where:** `uneven_tracks` in `src/mp4_edits.py`; `remux`, `copy_plain`, `copy_spatial_movie`, `read_join_inputs` and `lay_out_join` in `src/remux_helper.py`.
**Supersedes:** nothing.

**Issue:** [#160](https://github.com/MeedyaSuite/MacRemuxHelper/issues/160)
