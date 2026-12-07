# D-157 · A trimmed file is named <name>_trimmed.<extension> by default (editable, never replaces) and trimming shares the Joining start-method settings

**Date:** 2026-12-06
**Status:** in force

**Question:** what is a trimmed file called by default, and which settings choose how a section starts? (#322)
**Answer:** The default name is `<name>_trimmed.<extension>`, shown and editable before the job, numbered if taken, never replacing a file, with its own pattern in Settings, Output Names (D-143). The way a section starts (hidden lead-in, re-compression, keyframe; D-040, D-074) uses the same settings as Joining; Settings, Joining is renamed Trimming and Joining and its stored keys keep their names, so earlier choices carry over. Audio-only outputs and WebM are not trimmed in this version (an issue). Applied from D-143, not asked.
**Rules out:** a second set of start-method settings; replacing an existing file by name.
**Where:** `src/OutputName.swift`, `src/output_names.py`, the settings label; `tests/test_remux_trim.py`.
**Supersedes:** nothing.

**Issue:** [#322](https://github.com/MeedyaSuite/MacRemuxHelper/issues/322)
