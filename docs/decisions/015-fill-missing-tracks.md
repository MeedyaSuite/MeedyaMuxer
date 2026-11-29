# D-015 · A missing audio track copies the clip's audio; a missing subtitle track is empty

**Date:** 2026-11-29
**Status:** in force

**Question:** when one clip lacks an audio or subtitle track that another has, what fills it?
**Answer:** audio: by default a copy of that clip's audio in the same language, or its main track; the user can change any single track, including to silence. Subtitles and captions: an empty track.
**Rules out:** refusing a join only because track counts differ; inventing subtitle text.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.

**Issue:** [#44](https://github.com/MeedyaSuite/MacRemuxHelper/issues/44)
