# D-619 · A picture counts as the app's own only while proven and unchanged, and the notes file never blocks a job

**Date:** 2026-12-30
**Status:** in force
**Question:** After D-616 and D-617, when may the app move or replace a picture it finds, and may the sing-along notes stop a job?
**Answer:** Applied from the owner's principle "never lose the only good copy", after an independent review found four faults. This is not a new choice by the owner.
(1) Being listed in an earlier manifest is not proof the app made a picture: builds 105 to 115 also listed pictures they had only kept. Each manifest now records a checksum for every picture it lists, and a picture is the app's own only while it still matches. Without a checksum, it counts only when that manifest says it replaced it, or it holds the same bytes as a picture saved now.
(2) A picture is never moved to the Trash in favour of one with fewer pixels.
(3) When two copies of a picture differ, the one the person changed or added is the one used.
(4) The sing-along notes only explain the other files: a different notes file is kept, ours is not saved, and the job goes on. The notes no longer differ between MP4 and MKV.
**Rules out:** trashing or replacing a picture on the strength of a listing alone; refusing or numbering a job because of a notes file.
**Costs:** some old pictures the app did make cannot be proven and now stay in the folder, named in the Run Log.
**Known gap:** without a new lookup, a smaller picture can still replace a larger one the app saved.
**Where:** `proven_pictures`, `local_artwork`, `retired_names`, `publish_flat_package` and `plan_subtitle_names` in `src/engine/library_metadata.py`; `src/engine/subtitle_files.py`; `tests/test_library_names.py`.
**Refines:** D-555, D-616, D-617.
**Issue:** #568
**Refined by:** [D-620](620-without-a-lookup-the-apps-picture-is-never-replaced-by-a-smaller-one-and-only-a-picture-the-person-changed-goes-first.md)
**Superseded in part by:** [D-621](621-without-a-lookup-pictures-already-there-are-never-touched-only-missing-ones-are-added.md)
