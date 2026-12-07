# D-216 · The worker tells the app about catalog choices only in lines that carry the run's token; "Always Use These" makes automatic lookup the setting

**Date:** 2026-12-07
**Status:** in force

**Question:** How does a worker, which cannot write the app's settings, report "Always Use These", a held file, a remembered show or "skip all"?
**Answer:** By printing `MEEDYA_REMEMBER_CATALOGS`, `MEEDYA_CATALOG_REVIEW`, `MEEDYA_CATALOG_SHOW` or `MEEDYA_CATALOG_SKIP_ALL` followed by `=<run token>:<json>`; the app acts only on a line with this run's token (the rule used for `MEEDYA_UNAGREED_LOSSES`), so text inside a file can never change a setting or add to a list. In "Ask which catalogs to search each time" mode (single jobs only; a queue or batch never shows the question), the question is followed by Just This Time or Always Use These; the second ticks the chosen catalogs and switches the mode to automatic. A held file is added to the list only when its job finished.
**Rules out:** A worker writing settings itself; accepting a message without the token; a queue showing the provider question.
**Where:** `app_message`, `offer_always_use` in `src/remux_helper.py`; `CatalogChoices.remember/held/show/skipAll` in `src/CatalogChoices.swift`; `tests/catalog_choices_check.swift`.
**Supersedes:** Nothing.

**Issue:** [#370](https://github.com/MeedyaSuite/MacRemuxHelper/issues/370)
