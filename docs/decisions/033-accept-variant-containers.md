# D-033 · Further video and audio file types are accepted

**Date:** 2026-11-30
**Status:** in force

**Question:** which input types should be accepted, and which outputs offered?
**Answer:** the owner listed mpg, mp3, mpa, h264, ac3, ac4, aac, avi, wmv, wma, m4v, m4a, mka, mk3d, oga, ogv, webm, opus, vorbis and asked for other useful ones; outputs must match the tracks, with subtitles not restricting them. The assistant chose to copy these as they are, verified track by track, and added WebM and FLAC outputs.
**Rules out:** offering an output that would need re-encoding.
**Where:** `src/plain_copy.py`, `src/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.

**Issue:** [#63](https://github.com/MeedyaSuite/MacRemuxHelper/issues/63)
