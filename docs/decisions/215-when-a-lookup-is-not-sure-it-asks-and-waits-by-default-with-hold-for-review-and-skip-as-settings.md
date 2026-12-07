# D-215 · When a lookup is not sure it asks and waits by default; "Hold for review" and "Skip" are settings

**Date:** 2026-12-07
**Status:** in force

**Question:** What happens to a file when a lookup is not sure which entry it is (several close entries, or none)?
**Answer:** Owner decision, 7 December 2026: the app pauses and asks, and asks only then. Settings, Catalogs has "When a lookup is not sure": Ask me and wait (DEFAULT), Hold for review and carry on at the end, or Skip the lookup. It applies to a single job, a batch, the queue and a join. The question names the file, shows the close entries (each with its catalog), and offers Search another name, Enter a catalog ID or link, Skip this file (the Cancel button) and Skip all uncertain files in this run (remembered for the rest of the run). Why it paused ("3 close matches: ...") goes in the Run Log. Stop and quit stay safe while a question is open (Stop ends the dialog with the worker; the original is never touched). A paused unattended run waits, so the guide tells people who leave a run alone to choose Hold for review. Hold: the file is finished with the tags it already had, listed under "Needs review" in the Queue tab with Resolve and Skip; Resolve opens it in the Metadata tab and starts the manual lookup. The "carry on and ask at the end" text of the first plan is now this option, not the default. Every file's lookup result and the catalog and entry used are in the Run Log.
**Rules out:** A stopped overnight run being the default for nobody; silent guesses; asking when one entry is clearly right.
**Where:** `lookup_automatic`, `ask_uncertain` in `src/remux_helper.py`; `src/CatalogChoices.swift`; the Needs review list in `src/MacRemuxHelperApp.swift`; Settings in `src/CatalogSettings.swift`; `tests/test_catalog_auto.py`, `tests/test_catalog_choices.py`.
**Supersedes:** Nothing recorded earlier (no earlier decision covered this).

**Issue:** [#370](https://github.com/MeedyaSuite/MacRemuxHelper/issues/370)
