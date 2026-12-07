# D-230 · Automatic lookups decide each file on its own and no show is remembered

**Date:** 2026-12-07
**Status:** in force

**Question:** When an automatic lookup has matched a show (confidently, or because the person picked it), should the app remember it and use it for the other files of that show? (owner, 7 December 2026, answering a question.)
**Answer:** No. Each file is decided on its own. The app does not remember a chosen or confident show and reuse it for other files: not within a run, not within a session, and not across queued, batched or joined runs. Queued files may be for different shows or films, or two shows may share one name, and a carry-over could tag a wrong show. In an unsure season the person may be asked once per episode; that is accepted.
**Rules out:** remembering a show across files, runs or sessions; the worker sending the app a remembered show (`MEEDYA_CATALOG_SHOW`) and the app sending it back (`catalogShows`); treating a remembered show's loose catalog name as sure. Everything else in D-214 to D-218 stays: thresholds, ask / hold / skip, skip all, the Needs review list, "Always Use These", and the token check on the other worker messages.
**Where:** `src/catalog_lookup.py` (`resolve`, `decide`, `rank_candidates`, `Outcome`); `src/remux_helper.py` (`lookup_automatic`, worker settings); `src/CatalogChoices.swift` and `src/MacRemuxHelperApp.swift` (the show message and the stored shows removed); `tests/test_catalog_auto.py`; `tests/catalog_choices_check.swift`; `docs/USER_GUIDE.md`; `docs/plans/metadata-lookups.md`.
**Supersedes in part:** [D-214](214-a-match-is-applied-silently-only-when-it-is-clearly-the-right-one-the-thresholds-live-in-one-place-and-a-confident-show-is-remembered.md), only the clause "a confident show is remembered". The rest of the automatic-lookup decisions is untouched.

**Issue:** [#386](https://github.com/MeedyaSuite/MacRemuxHelper/issues/386)
