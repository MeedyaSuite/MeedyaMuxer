# D-342 · When a job writes to the Time Machine drive, the app asks before stopping the running backup

**Date:** 2026-12-11
**Status:** in force

**Question:** If a job's output is on the same physical disk that Time Machine backs up to, what should the app do about a backup that is running?
**Answer:** Owner's words: "If the available setting doesn't already give permission for Time Machine to be paused, ask the user each time the output path is on the same physical disc as Time Machine backups." So: a setting lets the person give permission once ("always stop a running backup while a job writes to the same drive"); where it is not given (the default), the app asks each time before the job starts. "Stopping" ends only the backup that is running now (`tmutil stopbackup`, no admin rights). The app never disables Time Machine, never asks for an admin password, and says plainly that macOS may start another backup later.
**Rules out:** stopping a backup without permission; turning Time Machine off; any admin prompt.
**Where:** GitHub #537; build 84.
**Supersedes:** none.
