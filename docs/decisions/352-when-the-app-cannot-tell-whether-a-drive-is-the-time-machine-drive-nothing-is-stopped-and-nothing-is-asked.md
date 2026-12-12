# D-352 · When the app cannot tell whether a drive is the Time Machine drive, nothing is stopped and nothing is asked

**Date:** 2026-12-12
**Status:** in force

**Question:** Sometimes the app cannot tell whether the output drive is on the same physical disk as the Time Machine backups. Examples are a network share, a disk image, a failed check of the disk, or a drive that is not mounted. What should happen then?
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. Nothing is stopped and nothing is asked. A line goes in the Run Log only where 'cannot tell' is the honest thing for the person to know. The answer 'cannot tell' is never treated as 'same disk'.
**Rules out:** Stopping a backup, or asking the person, on a guess that the drives are the same; hiding from the person that the app could not tell.
**Where:** Build 84. Plan P7 (the same-disk check in `src/TimeMachineDrive.swift`, and its 5-second timeout). GitHub #537.
**Refines:** [D-342](342-when-a-job-writes-to-the-time-machine-drive-the-app-asks-before-stopping-the-running-backup.md).
**Supersedes:** none.
