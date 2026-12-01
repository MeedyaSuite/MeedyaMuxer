# D-086 · On exFAT and FAT32, saving keeps the placeholder-then-replace last resort, and the documents say so

**Date:** 2026-12-01
**Status:** in force

**Question:** on drives where neither hard links nor the exclusive rename work (exFAT and FAT32), how is a finished file put under its final name, and what do the documents say about a force-quit or power cut? (#68, #175.)
**Answer:** applied from the owner's standing principles, not asked: saving there uses the placeholder-then-replace last resort (an empty file is made under the final name, then the finished file replaces it). A force-quit or a power cut between the two steps can leave an empty file under the name; Stop cannot. An existing file is never replaced. The documents are corrected to say so, because the earlier wording said it was fixed. A hidden reservation file beside the target is only an option, noted in #175, because it has a small window in which another program's file could be overwritten ("never lose the only good copy" weighs against it).
**Rules out:** claiming in any document that a kill or power cut cannot leave an empty file on exFAT or FAT32.
**Where:** `_rename_without_replacing` and the last resort in `publish_file`, `src/library_metadata.py`; documents `docs/PROJECT_PLAN.md`, `docs/plans/run-plan.md`, `docs/USER_GUIDE.md`, `README.md`.
**Supersedes:** nothing.

**Issue:** [#175](https://github.com/MeedyaSuite/MacRemuxHelper/issues/175), [#68](https://github.com/MeedyaSuite/MacRemuxHelper/issues/68)
