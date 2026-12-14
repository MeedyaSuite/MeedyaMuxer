# D-417 · An old picture of a different file type goes to the Trash when a new lookup saves its replacement, and stays if the Trash refuses

**Date:** 2026-12-14
**Status:** in force

**Question:** A new lookup saves `poster.png` where an old `poster.jpg` was. The old picture is no longer used. Should the app leave it and say "you can delete it" (D-380), or move it to the Trash?
**Answer:** Owner's choice, 14 December 2026 (question tool): move it to the Trash, where it can be got back. Only the old picture of the same role, in the same folder, with a different file type, is moved, and only while it is still a plain file. If the Trash refuses, the picture stays exactly where it is and the Run Log says so. Without a Trash available, the old behaviour stands (named as no longer used). The package manifest still lists it as no longer used.
**Rules out:** deleting it for good; renaming it; touching any other file; moving it to the Trash when no new lookup fetched that kind of picture.
**Where:** `src/library_metadata.py` (`publish_flat_package`), `tests/test_sidecar_artwork.py`, `docs/USER_GUIDE.md`; GitHub #556 item 4.
**Refines:** none.
**Supersedes:** [D-380](380-an-old-picture-of-a-different-file-type-is-named-as-no-longer-used-and-never-deleted-applied-from-the-principles.md) in part (it said the old picture is never moved or removed).
