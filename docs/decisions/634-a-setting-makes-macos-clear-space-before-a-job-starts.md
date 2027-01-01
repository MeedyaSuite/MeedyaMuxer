# D-634 · A setting makes macOS clear space before a job starts

**Date:** 2027-01-01
**Status:** in force

**Question:** Can there be a setting which, if enabled, forces macOS to release clearable space at the start, if needed? And may a test that makes the drive look nearly full be run on the owner's Mac?
**Answer:** The owner asked for the setting, and answered "Yes, run it (Recommended)" to the test. The setting is off by default. The app reserves space (no data written) until the drive is held at 11 GB free, lets it go, waits for the space to show, then starts; a job that fitted the forecast still starts if the figures lag.
**Measured (one Mac, one run):** macOS reacted within 5 seconds; cleared 79.9 GB of local iCloud copies at once although it asked for 3.1 GB; then removed a backup snapshot over 127 seconds; 2 seconds after release only 96 GB read as free, 168 GB a few minutes later.
**Rules out:** turning it on by default; deleting snapshots or iCloud copies ourselves; private system calls; running it in a join check or for optional extras; more than once for a drive in one job.
**Implemented in:** `src/engine/make_room.py`, `free_space.check`, `ClearableSpace` in `src/apple/FFmpegSide.swift`.
**Supersedes:** nothing.
**Related:** D-633, D-518 (no per-file choice: it is about the Mac).
**Issue:** #804
