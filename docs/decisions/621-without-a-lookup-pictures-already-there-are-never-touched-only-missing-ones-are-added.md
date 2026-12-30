# D-621 · Without a lookup, pictures already there are never touched; only missing ones are added

**Date:** 2026-12-30
**Status:** in force
**Question:** Put to the owner: "Pictures beside your films: the review still finds cases where saving again WITHOUT looking the title up moves a picture you chose to the Trash. How should a save without a lookup treat pictures that are already there?"
**Answer:** The owner's choice, 30 December 2026: "Never touch them (Recommended)".
So, without a lookup, pictures already beside the video (season pictures too) are never replaced, renamed or moved to the Trash; only missing names are added. A name counts as there whatever its file type. The owner accepted that when one of two copies of a picture is swapped by hand, the other keeps the old picture until the next lookup.
Replacing, removing a picture of another file type and tidying away the plain names of earlier builds happen only when the run fetched pictures by a lookup, and then only under the proof and size rules already in force.
**Rules out:** any change to an existing picture on a save without a lookup, even one the app made itself.
**Supersedes:** D-616 in part (its point 8: old plain files now go only after a lookup); D-619 in part (point 3: the changed copy no longer replaces the other copy without a lookup); D-620 in part (point 3, adopting a changed picture, is removed; point 2's "unless the person chose the new one" no longer applies, as nothing is replaced without a lookup).
**Where:** `publish_flat_package` in `src/engine/library_metadata.py`; `tests/test_library_names.py`; "Where files go" in the guide.
**Issue:** #568
