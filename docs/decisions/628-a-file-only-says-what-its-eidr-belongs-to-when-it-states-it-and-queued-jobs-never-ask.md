# D-628 · A file only says what its EIDR belongs to when it states it, and queued jobs never ask

**Date:** 2026-12-31
**Status:** in force
**Question:** Details of D-627 that the owner's answer did not cover. Settled from the owner's principles (when unsure change nothing or keep both and report), not put to the owner and not the owner's own choice.
**Answer:**
1. The kind of title an EIDR belongs to is noted as the file is read. "Film" counts only when the file's own tag states it and this app has not saved a record there, because the app writes its guess of "film" into files. Otherwise the kind is not known, and it is then no sign of a different title.
2. A queue, batch, unattended run or a failed dialog never asks: the old number is kept, the new one is named in the Run Log, and a later lookup by hand asks.
3. A number kept because no new one could be had is marked as maybe another title's, so the next lookup tries again.
4. The wait Wikidata asks for is honoured up to one day.
**Rules out:** treating a guessed "film" as proof of a different title; a dialog during a queued job.
**Supersedes:** D-626 in part (a change of kind counts only when the file states its kind).
**Where:** `note_eidr_for` in `src/engine/library_metadata.py`; `fill_eidr` and `ask_eidr` in `src/engine/remux_helper.py`; `src/engine/eidr.py`.
**Issue:** #788
