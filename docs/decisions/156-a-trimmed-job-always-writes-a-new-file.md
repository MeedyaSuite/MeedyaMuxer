# D-156 · A trimmed job always writes a new file; Replace Original and Move Original to Trash are off for a trim

**Date:** 2026-12-06
**Status:** in force

**Question:** may a trimmed remux replace the original, or move it to the Trash? The part that was cut away would then exist nowhere. (#322)
**Answer:** No. A trimmed job always writes a new file. The worker refuses a trim together with Replace Original or Move Original to Trash, whatever the app sends, and the app switches both off with the reason when a trim is set. Applied from "never lose the only good copy" and D-030's precedent for outputs that hold less than the original, not asked.
**Rules out:** replacing or trashing the original after a trim.
**Where:** `remux_trim.refusals`, `run_native_job`; `tests/test_remux_trim.py`.
**Supersedes:** nothing.

**Issue:** [#322](https://github.com/MeedyaSuite/MacRemuxHelper/issues/322)
