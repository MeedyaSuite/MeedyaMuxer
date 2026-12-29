# D-600 · Fix Streaming Layout in the app runs through the queue, checks 25 files at a time, and passes a cloud stand-in on under its own name

**Date:** 2026-12-30
**Status:** in force

**Question:** How does the app side of D-596 start the repair, show progress while it checks many files, and treat the small stand-in file a cloud service leaves for a file that is not on this Mac (named like `.Film.mp4.icloud`)?
**Answer:** (owner's plan for the app half, applied from it; no new owner choice)
- **Fix Now** adds the job to the queue and starts the queue, so jobs already waiting run too (the same behaviour as Remux All Now with other jobs waiting). **Add to Queue** only adds it. Nothing changes before the question is answered, and Cancel changes nothing.
- The check before the question sends the worker 25 files per call, so "Checking 30 of 52…" moves, Cancel (Stop) works between and during calls, and one very long list is never one long wait. The answers are added together.
- A cloud stand-in found inside a chosen folder is passed to the worker under its own name, not mapped to the real name: the real file does not exist on disk, and the worker names a stand-in "only in the cloud", so it is shown as skipped and nothing is downloaded.
- A folder inside a chosen folder that is on another disk is named and not entered; a folder chosen directly is always entered.
- The queue job holds no file claims for the whole list (each held claim keeps an open file); the worker claims each file as it reaches it. A saved layout job is saved as version 2 and a changed or missing file does not stop it from being restored, because the worker judges every file again when it reaches it.
**Rules out:** claiming every file of a library when the job is added; mapping a stand-in to a real name that is not on the disk; one worker call for any number of files; running a repair before the question is answered.
**Where:** `src/apple/LayoutFix.swift`, `src/apple/LayoutFixSheet.swift`, `src/apple/DroppedFiles.swift` (`LayoutWalk`), `src/apple/QueueJobs.swift`, `src/apple/QueueStore.swift`, `src/apple/MacRemuxHelperApp.swift` (`fixLayout(of:)`, `addLayoutJob`, `finishLayout`); tests `tests/test_layout_fix_app.py`, `tests/layout_fix_check.swift`.
**Refines:** D-596 (the app half of Fix streaming layout), D-531 (the folder walk) by back-pointer only.
**Supersedes:** none.
**Refined by D-606** (network drives are now repaired; see D-606).

**Issue:** [#749](https://github.com/MeedyaSuite/MeedyaMuxer/issues/749)
