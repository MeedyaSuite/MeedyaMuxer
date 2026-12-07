# D-213 · Every catalog search retries with ": " for a spaced dash (and without a trailing year or country) before concluding "not found"

**Date:** 2026-12-07
**Status:** in force

**Question:** A name such as "Law & Order - Special Victims Unit" finds nothing; must the person retype it?
**Answer:** No. One shared helper (`catalog_lookup.search_with_variants`) runs a search with the name, then with every spaced hyphen, en dash or em dash made `: `, then with a trailing `(year)` or `(country)` removed, and stops at the first form that gives a usable candidate (one that passes the name test, not merely any result). Every catalog goes through it, in the manual, queue and automatic paths. The Run Log says "Searched 'X' then 'Y'". The reverse (`: ` to ` - `) is never tried; an unspaced hyphen (Spider-Man) is never touched; at most two retries per catalog. Only when all forms fail is the person asked, and the question names every form tried. The owner's 7 December 2026 message ("use the silent retry and the other normalisations before concluding not found") widened the plan's one retry to these two.
**Rules out:** Retyping by the person; the reverse conversion; changing an unspaced hyphen; unbounded retries.
**Where:** `src/catalog_lookup.py` (`search_name_variants`, `search_with_variants`), `variant_search` and the adapters in `src/remux_helper.py`; `tests/test_catalog_auto.py`.
**Supersedes:** Nothing.

**Issue:** [#371](https://github.com/MeedyaSuite/MacRemuxHelper/issues/371)
