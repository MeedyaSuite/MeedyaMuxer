# D-102 · A join's detail approval covers only the losses that were predicted and shown

**Date:** 2026-12-02
**Status:** in force

**Question:** When a user chooses "Continue Without Them" for a join, does that approve every loss the final check of the joined file then names, or only the ones that were predicted and shown? (#195 item 9, #178, #176, #177)
**Answer:** applied from the owner's principles ("never lose data quietly"; "when unsure change nothing"), not asked. The approval covers the losses shown when it was given and the ones the first clip is predicted to lose in the chosen format (language, title, chroma location, reel name). Any other loss named at the end stops the join, with the list and the sentence that they were not among the details agreed to be left out. A prediction names a loss without the detail in brackets, so a loss is matched without its bracket. The remux flow, which already sends an exact list from the app, is unchanged.
**Rules out:** one approval standing for a whole class of unpredicted losses in a join.
**Where:** `agree_to_losses`, `predicted_name` and `run_join_job` in `src/remux_helper.py`; `tests/test_inventory.py`.
**Supersedes:** nothing.

**Issue:** [#195](https://github.com/MeedyaSuite/MacRemuxHelper/issues/195)

**Superseded in part by:** D-113
