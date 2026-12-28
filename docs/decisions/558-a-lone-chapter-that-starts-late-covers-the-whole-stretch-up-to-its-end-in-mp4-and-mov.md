# D-558 · A lone chapter that starts late covers the whole stretch up to its end in MP4 and MOV

**Date:** 2026-12-26
**Status:** in force

**Question:** An MKV with ONE chapter ("Credits") that starts late (26:06 to the end of the film at 26:38.869) failed the check after writing an MP4: it should run 0:00.000 to 26:38.869 but came out 0:00.000 to 0:32.095. MP4 and MOV chapters begin at 0, so the late first chapter is moved to 0 (#127). With a chapter after it, the first one ends where the next starts. With nothing after it, FFmpeg kept the chapter's own length, so a 32 second "Credits" chapter labelled the first 32 seconds of the film.
**Answer:** When the only chapter starts late, it is written from 0 to its own end (so it covers the whole stretch up to where it ended), matching what the check expects. Nothing is lost: name and end are kept, and the Run Log line for a moved first chapter now also says it covers the whole stretch up to where it ended. Files with more than one chapter behave as before. The check was not weakened.
**Rules out:** a short "Credits" chapter labelling the first seconds of the film; loosening the chapter check to accept a wrong end.
**Where:** the chapter list handed to FFmpeg in `_remux` and the moved-chapter Run Log line in `src/engine/remux_helper.py`; `tests/test_b109_lone_chapter.py`.
**Supersedes:** none.

**Issue:** [#721](https://github.com/MeedyaSuite/MeedyaMuxer/issues/721)
