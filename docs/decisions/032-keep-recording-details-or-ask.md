# D-032 · Recording details survive a copy, or the user is asked first

**Date:** 2026-11-30
**Status:** in force

**Question:** what happens to device, location, camera and other recording details?
**Answer:** the owner: all of them must be kept in the output, and device and location were only examples; where the chosen format cannot keep something, the user is prompted to confirm or change the output format. The assistant chose: MOV, MP4 and M4A have missing details put back; a QuickTime recording with timed data or spatial audio goes to MOV or MP4 as a complete copy without track options (an exact file copy for MOV).
**Rules out:** losing any recording detail without the user agreeing first.
**Where:** `src/recording_details.py`, `src/remux_helper.py`, `src/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.

**Issue:** [#63](https://github.com/MeedyaSuite/MacRemuxHelper/issues/63)
