# D-626 · EIDR: what is sent, and when an old number is dropped

**Date:** 2026-12-31
**Status:** in force
**Superseded in part by:** D-627 (what happens to a number when the title changes), D-628 (when a change of kind counts).
**Question:** not put to the owner. These are NOT the owner's own choices: a review of the D-623 build found faults, and the assistant settled these refinements of D-624 from the owner's principles (when unsure, change nothing). The owner may change any of them.
**Answer:**
- Only IDs that this lookup or the person set or confirmed are sent to Wikidata. Skipping a lookup sends nothing.
- An old EIDR is dropped only when the IMDb, TMDB or TheTVDB number changes from one number to a different one, or the file changes between film and episode. Apple's numbers never count. A number typed in the same job is never dropped.
- A dropped number is named in the Run Log and kept in `EIDRFormerIds`. It does not count as cleared by the person, so a later lookup may fill the field.
- A valid number already in a file is written in its full upper-case form.
- If Wikidata asks the app to wait more than 5 seconds, it is not asked again for at least an hour.
**Rules out:** sending an ID only because the file already had it; dropping a number because a store entry changed.
**Supersedes:** D-624 in part ("A changed catalog ID drops the old number" and the empty-value meaning of a dropped number).
**Where:** `TrackedIds` and `fill_eidr` in `src/engine/remux_helper.py`; `src/engine/eidr.py`; `tests/test_eidr.py`.
**Issue:** #788
