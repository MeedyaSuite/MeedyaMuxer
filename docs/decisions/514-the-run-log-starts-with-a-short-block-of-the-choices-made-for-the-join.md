# D-514 · The run log starts with a short block of the choices made for the join

**Date:** 2026-12-22
**Status:** in force

**Question:** to diagnose a refused or wrong join, what the person chose for that run (output format, which clip's audio format is matched, how each audio row was filled, speaker choice, drift choice, picture shape setting, the pre-selected join audio format setting) must be visible in the Run Log. Should it be listed?
**Answer:** yes. A join's Run Log starts, right after the log path, with a block "Choices for this join:" in plain words: the output file and format, the clips in order, how each audio row is filled from each clip (or silence), the speaker choice, what each audio track is converted to (a clip's format or lossless ALAC, FLAC or PCM), the sound drift limit and what happens above it (MP4 and MOV), the picture shape setting and any note that a clip's wrapper was overruled by its video (D-512), the Setting "When joined audio must be converted, pre-select", and the quick check, plain chapters and details-loss agreements. It holds only names the log already shows (file names, settings), no secrets and no personal data. Listing the block can never stop a join.
**Rules out:** leaving the choices out of the log; putting anything but file names and settings into it.
**Where:** `join_choices_lines` and `run_join_job` in `src/engine/remux_helper.py`; the app sends the setting as `audioPreselect` (`src/apple/MacRemuxHelperApp.swift`); `tests/test_join_own_shape.py`.
**Supersedes:** none.
**Refined by:** [D-561](561-the-run-log-holds-a-header-a-plain-summary-and-each-line-once-and-a-failed-job-says-its-reason-in-the-status-line.md)
