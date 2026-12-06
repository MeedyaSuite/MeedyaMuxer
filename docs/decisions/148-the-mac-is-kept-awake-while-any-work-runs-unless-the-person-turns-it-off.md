# D-148 · The Mac is kept awake while any work runs, unless the person turns it off

**Date:** 2026-12-06
**Status:** in force

**Question:** may long jobs be stopped by the Mac going to sleep, and what does the app do about it? (#317)
**Answer:** the owner, 6 December 2026: while the app is processing (a join, remux, queue, export, save, read or analysis, chapter save or chapter picture) it prevents the Mac's idle sleep, which also keeps the disks awake. One assertion (`ProcessInfo.beginActivity` with idle system sleep, automatic termination and sudden termination disabled, and a reason naming the app) is taken when the first piece of work starts and let go when the last ends, fails or is stopped, and when the app quits; the Run Log says "Keeping the Mac awake" and "No longer keeping the Mac awake". The setting "Keep the Mac awake while processing" is on by default. The display may still turn off and the screen may still lock. Honest limits, stated in the guide: an app cannot stop a shut down, restart or logout the person asks for (the app then stops the job as Stop does, removes its working files, and quits, without a question that would hold the shutdown up), a forced shut down, closing the lid of a Mac on battery, or a power cut. The option for sleep that happens suddenly with the lid closed does not exist in the Foundation interface and was not used.
**Rules out:** holding the display awake; holding the Mac awake when nothing is running; an assertion that can stay held after the work ends; a setting that defaults to off.
**Where:** `AwakeKeeper` in `src/SettingsStore.swift`; `refreshAwake` and the General settings in `src/MacRemuxHelperApp.swift`; `src/ChapterEditor.swift`; `tests/awake_check.swift`, `tests/test_completion_action.py`.
**Supersedes:** nothing.

**Issue:** [#317](https://github.com/MeedyaSuite/MacRemuxHelper/issues/317)
