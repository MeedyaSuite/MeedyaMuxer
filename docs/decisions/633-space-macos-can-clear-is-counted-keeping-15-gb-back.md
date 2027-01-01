# D-633 · Space macOS can clear is counted, keeping 15 GB back

**Date:** 2027-01-01
**Status:** in force

**Question:** Finder showed 173 GB available while a join needing 115 GB was refused because 92 GB was empty. Which figure should the space checks use?
**Answer:** The owner asked for the app to deal with storage space properly. Applied from that and the standing principles: a job may count on the space macOS says it can clear, keeping 15 GB back, and says so. A job that relies on it pauses while the drive is nearly full. A full drive stops the job at once. A setting, on by default, turns it off; there is no per-file choice, as it is about the Mac (D-518). The owner may change any of this.
**Rules out:** refusing on the empty figure alone; deleting backup snapshots or iCloud copies ourselves; trying another join method after the drive filled; counting a forecast on a drive that gives none.
**Implemented in:** `src/engine/free_space.py`, `job_control.SpaceGuard`, `join_space.report`, `ClearableSpace` in `src/apple/FFmpegSide.swift`.
**Supersedes:** nothing.
**Related:** D-142 (its check now counts clearable space), D-606, D-609.
**Issue:** #803
