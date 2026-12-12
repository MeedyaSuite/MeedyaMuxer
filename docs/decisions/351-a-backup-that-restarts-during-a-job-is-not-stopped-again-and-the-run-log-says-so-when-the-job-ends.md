# D-351 · A backup that restarts during a job is not stopped again, and the Run Log says so when the job ends

**Date:** 2026-12-12
**Status:** in force

**Question:** A Time Machine backup can start again by itself while a job is running, after the app has already stopped one. Should the app stop that new backup too? And should the person be told?
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. No. A backup that starts again during the job is not stopped a second time. When the job ends, the Run Log says that a backup is running again, so the person knows why the drive is busy.
**Rules out:** Stopping the same drive's backup over and over during one job; leaving the restarted backup out of the Run Log.
**Where:** Build 84. Plan P7, the job-end check that writes the Run Log line. GitHub #537.
**Refines:** [D-342](342-when-a-job-writes-to-the-time-machine-drive-the-app-asks-before-stopping-the-running-backup.md).
**Supersedes:** none.
