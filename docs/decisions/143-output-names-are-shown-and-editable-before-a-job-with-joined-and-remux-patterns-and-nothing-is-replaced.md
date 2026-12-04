# D-143 · Output names are shown and editable before a job, joins end in _joined and same-format remuxes in _remux, and nothing is replaced

**Date:** 2026-12-04
**Status:** in force

**Question:** choosing where to save showed only the folder. What should output files be called, and where is the name seen and changed? (#306)
**Answer:** the owner, 4 December 2026: a join is named `<first clip name>_joined.<extension>` by default, and a remux named `<name> - remux.<extension>` before is now `<name>_remux.<extension>`. Applied from the standing principles, not asked: where a change of format gave `<name>.<extension>`, it still does. Every workflow shows the final name before the job; the Joining tab's field replaces the save dialog. The extension follows the format and keeps the typed part. A default that is taken (on the drive or by a queued job, ignoring capitals and Unicode normalisation) gets a number; a typed name is never changed for the person, who is offered the next free one. Settings, Output Names, holds a pattern for each workflow, with these defaults, for jobs added later; a queued job keeps its name. The worker enforces the same rules as the app. Nothing is ever replaced (D-086); replacing the original stays its own explicit option.
**Rules out:** replacing an existing file from a name field or dialog; renaming a queued job when a setting changes; changing a typed name silently; a pattern without the source's name.
**Where:** `src/OutputName.swift`, `src/OutputNameViews.swift`, `src/MacRemuxHelperApp.swift`; `src/output_names.py`, `run_join_job` and `run_native_job` in `src/remux_helper.py`; `tests/test_output_names.py`, `tests/output_name_cases.json`; the guide's "Output names"; the workflow list in `docs/plans/join-space-and-output-names.md`.
**Supersedes:** nothing.

**Issue:** [#306](https://github.com/MeedyaSuite/MacRemuxHelper/issues/306)
