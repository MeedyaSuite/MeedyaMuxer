# D-627 · What happens to an EIDR when the title changes is a setting; the default replaces it only when a new one is found

**Date:** 2026-12-31
**Status:** in force
**Question:** Put to the owner: "You look a file up again and it's matched to a different film or episode. It already has an EIDR ID number. What should MeedyaMuxer do?" Options offered: keep it and warn; replace only if found; keep removing it automatically.
**Answer:** The owner, 31 December 2026, in their own words: "Configurable. Ocluds a forth option: ask user which to keep, if found. Default behavior: replace only if found".
Read as: a setting with the three options offered plus a fourth, "ask which to keep, if a new one is found". The default is "replace only if found". ("Ocluds" read as "include".)
**Rules out:** removing an EIDR by default when no new one is found.
**Supersedes:** D-624 and D-626 in part (a changed catalog ID no longer drops the number by default).
**Where:** `fill_eidr` in `src/engine/remux_helper.py`; `eidr_change` in `src/engine/catalog_lookup.py`; Settings, Catalogs and Look Up & Tag.
**Issue:** #788
