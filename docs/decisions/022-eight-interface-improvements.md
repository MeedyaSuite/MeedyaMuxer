# D-022 · Stop, notifications, remembered choices and other interface additions

**Date:** 2026-11-30
**Status:** in force

**Question:** which of the eight suggested interface improvements should be built?
**Answer:** all eight, done thoroughly. The assistant chose these behaviours: Stop asks first; a stop that arrives while a file is being saved waits, and once the output exists the job finishes; a stopped queue job returns to the front and the queue pauses; tool setup and metadata work cannot be stopped; notifications appear only while another app is in front; opened files go to the tab in view, or to Remuxing.
**Rules out:** leaving part-written files after a stop; interrupting publication or the move of an original to the Trash.
**Where:** `src/job_control.py`, `src/remux_helper.py`, `src/MacRemuxHelperApp.swift`, `BuildApp.command`.
**Supersedes:** nothing.

**Issue:** [#55](https://github.com/MeedyaSuite/MacRemuxHelper/issues/55)
