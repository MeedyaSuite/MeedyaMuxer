# D-620 · Without a lookup the app's picture is never replaced by a smaller one, and only a picture the person changed goes first

**Date:** 2026-12-30
**Status:** in force
**Question:** After D-619, which picture beside a video is used on the next save, and may a smaller one replace the app's own?
**Answer:** Applied from the owner's principle "never lose the only good copy", after a second review. This is not a new choice by the owner.
(1) A picture goes to the front only when its name has a recorded checksum and the file no longer matches it: the person changed it. A file with no record keeps its normal place, and does not beat a bigger picture the app saved.
(2) With or without a lookup, the app's picture is never replaced by one with fewer pixels, unless the person chose the new one. This closes the known gap in D-619 (#780). Where a size cannot be read, the earlier rules apply.
(3) A picture the person changed and the app then used is taken up, so a later change to the other copy of it is used for both.
**Rules out:** treating an older file with no record as the person's change; shrinking the app's picture without the person choosing it.
**Where:** `local_artwork` and `publish_flat_package` in `src/engine/library_metadata.py`; `tests/test_library_names.py`.
**Refines:** D-619.
**Issue:** #568
**Superseded in part by:** [D-621](621-without-a-lookup-pictures-already-there-are-never-touched-only-missing-ones-are-added.md)
