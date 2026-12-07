# D-214 · A match is applied silently only when it is clearly the right one; thresholds are in one place; a confident show is remembered

**Date:** 2026-12-07
**Status:** in force

**Question:** When does a lookup apply a catalog entry without asking?
**Answer:** Only when one entry is clearly right (names are compared ignoring case, accents and punctuation, with "&" as "and"). Episode: the show name (or an alias) equals, season and episode equal, the episode title equals when the file gave one, the show's year equals when the file gave one, and exactly one distinct entry passes. A film: the title equals, the year is known and equals, one distinct entry; a film with no known year is never applied without asking. When several different entries pass, the best is still applied only if it leads the next by `MARGIN` points (constants `SCORE_*` and `MARGIN` at the top of `src/catalog_lookup.py`, boundaries tested). "Possible" entries (loosened names, a year one off) are only ever offered, never applied. Across catalogs, Apple's match is applied last so its values win, and another catalog's match is added only when its episode title equals the first sure one (otherwise it is left out and the Run Log says so). A show matched confidently (or chosen by the person) is remembered for the run and the session, so its other episodes are not asked about again. Even when a catalog returns many results, one clearly best entry is applied without a question.
**Rules out:** Applying a fuzzy or year-less guess; asking again for each episode of a show already matched; a threshold written in several places.
**Where:** `src/catalog_lookup.py` (`rank_candidates`, `decide`, `score`, `resolve`); `lookup_automatic` in `src/remux_helper.py`; `tests/test_catalog_auto.py`.
**Supersedes:** Nothing.

**Issue:** [#370](https://github.com/MeedyaSuite/MacRemuxHelper/issues/370)
**Superseded in part by:** [D-230](230-automatic-lookups-decide-each-file-on-its-own-and-no-show-is-remembered.md) (the clause "a confident show is remembered": each file is decided on its own).
