# D-305 · The unsure-lookup question is asked in a sheet inside the app window; only the automatic question moves now

**Date:** 2026-12-10
**Status:** in force

**Question:** Where should the "which catalog entry is this file?" question appear inside the app, and should the other by-hand lookup questions move in the same piece of work? The owner chose: a sheet over the main window (a panel that must be answered first, like the end-of-queue countdown), and only the automatic question now, with the by-hand ones following as their own issue.
**Answer:** The automatic unsure-lookup question (issue #433, second half) is shown as a sheet over the main window, not a system dialog. It keeps every rule of D-215, D-216 and D-212: no timeout, the first entry selected and Return accepts, the TheTVDB credit shown, skip, skip all, the up-to-three search-again loop, and the run token on every message. It also shows "File N of M", the full path, what was read from the file and a match badge ("Strong match", "Possible match", "Found from your link or ID"). The app never brings itself to the front for the question; the Dock icon bounces and one notification appears. A watched Terminal launch keeps the system dialog. The by-hand questions (Look Up & Tag, Resolve…, "ask which catalogs each time") stay system dialogs for now and are tracked in issue #493. This applies D-152, D-212, D-215, D-216 and D-230 and replaces D-215's dialog wording only.
**Rules out:** answering a question by any code clicking for the person; bringing the window to the front by itself; a timeout; moving the by-hand questions in this piece of work.
**Where:** `src/remux_helper.py` (`ask_uncertain`, `dispatch`), `src/catalog_lookup.py` (`resolve`), new `src/CatalogQuestion.swift`, `src/MacRemuxHelperApp.swift`, `docs/USER_GUIDE.md`.
**Supersedes:** none.

**Issue:** [#433](https://github.com/MeedyaSuite/MeedyaMuxer/issues/433)
