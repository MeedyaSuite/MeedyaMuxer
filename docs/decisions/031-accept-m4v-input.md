# D-031 · M4V files are accepted

**Date:** 2026-11-30
**Status:** in force

**Question:** why are M4V files rejected, and can that be fixed?
**Answer:** the owner asked for it to be fixed. M4V is MP4 under Apple's name for video and is accepted wherever MP4 is, as input only. The assistant also chose: a file with Apple spatial audio is written to MOV or MP4 only as a complete copy of every track, with no track options, and its original is kept.
**Rules out:** refusing a file for the M4V extension; copying spatial video while dropping tracks or links.
**Where:** `src/remux_helper.py`, `src/AppleAudioCopy.swift`, `src/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.

**Issue:** [#59](https://github.com/MeedyaSuite/MacRemuxHelper/issues/59)
