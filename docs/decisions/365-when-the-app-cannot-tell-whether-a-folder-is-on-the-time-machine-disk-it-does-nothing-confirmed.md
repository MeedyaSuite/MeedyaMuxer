# D-365 · When the app cannot tell whether a folder is on the Time Machine disk it does nothing (confirmed by the owner)

**Date:** 2026-12-12
**Status:** in force

**Question:** D-352 (applied from the owner's principle "when unsure, change nothing") says that when the app cannot tell whether a job's saving folder is on the same physical disk as the Time Machine backups (a network share, a disk image, a tool that fails), it stops nothing and asks nothing. Should that stay?
**Answer:** Yes. Confirmed by the owner, 12 December 2026, when asked with the alternative "ask anyway".
**Rules out:** asking or stopping a backup when the disk cannot be identified.
**Where:** `src/TimeMachineDrive.swift`; build 84 package P7; GitHub #537.
**Refines:** [D-352](352-when-the-app-cannot-tell-whether-a-drive-is-the-time-machine-drive-nothing-is-stopped-and-nothing-is-asked.md).
**Supersedes:** none.
