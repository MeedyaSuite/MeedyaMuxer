# D-217 · Automatic lookup is the default with every configured catalog ticked, for every job source; Look Up & Tag stays manual

**Date:** 2026-12-07
**Status:** in force

**Question:** Where do the lookup choices apply and what are the defaults?
**Answer:** Owner, 6 and 7 December 2026: lookup is automated as much as possible and works for every job source: a single Remux Now, a batch, Run Queue and Queue Ready Files, and a join. Settings, Catalogs: "When a lookup runs" = Search automatically, and ask only when unsure (DEFAULT) or Ask which catalogs to search each time; TV episode and film catalogs are ticked separately (default: every catalog that is configured; one without its key or data folder is dimmed with the reason). Precedence is fixed: Apple TV, TheTVDB, TMDB, IMDb. The per-job Look Up Catalog Metadata switch still turns lookup off for a job. The Metadata tab's Look Up & Tag... stays fully manual. Choices are preferences (not secrets); keys stay in the Keychain.
**Rules out:** A separate lookup behaviour for the queue; fewer catalogs by default than Run Queue used before.
**Where:** `src/CatalogChoices.swift`, `src/CatalogSettings.swift`, `lookup_for_job` in `src/remux_helper.py`.
**Supersedes:** Nothing recorded earlier.

**Issue:** [#370](https://github.com/MeedyaSuite/MacRemuxHelper/issues/370)
