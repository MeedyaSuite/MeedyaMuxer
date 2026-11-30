# D-024 · Audio output formats follow the input tracks, without re-encoding

**Date:** 2026-11-30
**Status:** in force

**Question:** which audio outputs should be offered, and what happens with several audio tracks?
**Answer:** M4A, MP3 and OGG, offered according to the container and the format of the audio streams; remuxing never re-encodes. On several tracks the owner answered: if a format cannot hold them, offer it only when there is one track; if it can, give an output option relevant to the formats of the embedded tracks. Measured: MP3 holds exactly one track; OGG and M4A hold several, though some players play only the first OGG track. The assistant reads the answer as: MP3 only for a single MP3 track; M4A and OGG keep every track that fits and name any left out. Inputs include QTA.
**Rules out:** re-encoding to reach a format; offering MP3 for files with several audio tracks.
**Where:** `src/remux_helper.py`, `src/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.

**Issue:** [#58](https://github.com/MeedyaSuite/MacRemuxHelper/issues/58)
