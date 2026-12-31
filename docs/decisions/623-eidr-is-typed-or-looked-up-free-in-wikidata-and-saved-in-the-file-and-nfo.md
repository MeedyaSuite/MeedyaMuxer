# D-623 · EIDR is typed or looked up free in Wikidata, and saved in the file and .nfo

**Date:** 2026-12-31
**Status:** in force
**Question:** Put to the owner: "EIDR is an industry ID number for films and TV episodes. MeedyaMuxer does not write it today. Should it, and where should the number come from?"
**Answer:** The owner's choice, 31 December 2026: "Type it, or free lookup (Recommended)".
A field the number can be pasted into, filled from Wikidata when it has one, saved in the video file and the .nfo, under tag names written once in MeedyaSuite-specs for all the apps.
**Rules out:** a lookup in the EIDR registry that needs a paid account; tag names chosen by one app on its own.
**Supersedes:** none.
**Where:** `src/engine/eidr.py`; `library_metadata.py`, `meedyameta_fields.py`, `remux_helper.py` (`fill_eidr`); Settings, Catalogs; `tests/test_eidr.py`. Details settled from principles: D-624.
**Issue:** #788
