# D-242 · Build a small MusicBrainz lookup inside MeedyaMuxer now, and swap to the shared MeedyaSuite-core library later

**Date:** 2026-12-07
**Status:** in force

**Question:** Should the music lookup wait for a shared MusicBrainz library for the whole MeedyaSuite, or should MeedyaMuxer get its own small one now? (#391, plan question Q1)
**Answer:** the owner decided on 7 December 2026: build a small lookup inside MeedyaMuxer now, in standard-library Python, using the shared tag names, ID formats and matching rules from MeedyaSuite-core, and swap to the shared library when it can be called. None of the suite's MusicBrainz code can run inside MeedyaMuxer today: the Swift one in MeedyaConverter needs macOS 15 (MeedyaMuxer supports macOS 13), and the Rust one in MeedyaSuite-core has no command-line program or C interface, and both look up single songs only. Two copies of the search logic exist until the swap; a tracker issue holds the swap and a second holds the upstream work it waits for.
**Rules out:** waiting for the shared library before music tagging; adding a Rust program and toolchain to the app build for this work.
**Where:** `src/music_catalog.py` (the client), `src/catalog_lookup.py` (matching), `src/library_metadata.py` (music record). Plan: the #391 plan of 7 December 2026.
**Supersedes:** nothing.

**Issue:** [#391](https://github.com/MeedyaSuite/MacRemuxHelper/issues/391)
