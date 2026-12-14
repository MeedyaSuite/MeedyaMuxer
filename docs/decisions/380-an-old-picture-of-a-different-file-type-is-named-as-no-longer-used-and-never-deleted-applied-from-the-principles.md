# D-380 · An old picture of a different file type is named as no longer used, and never deleted (applied from the principles)

**Date:** 2026-12-13
**Status:** in force

**Question:** When a new catalog lookup saves `Film-poster.jpg` beside an old `Film-poster.png`, the old picture is not swapped (it has a different file type), so it just sits there unexplained. What should the app do about it?
**Answer:** Applied from the principles (D-376); owner may veto. The old picture is left exactly as it is (never deleted, renamed or changed), and the Run Log, the notes and the package manifest name it as no longer used so the person can delete it. This applies only when a new lookup fetched that kind of picture; with no lookup nothing is said. It extends the existing "no longer used" list, which until now covered only misnamed season pictures.
**Rules out:** deleting or renaming the old picture; naming it when no new lookup was done.
**Where:** `src/library_metadata.py` (`publish_flat_package`), `tests/test_sidecar_artwork.py`, `docs/USER_GUIDE.md`; GitHub #558 item 3, #556 item 4.
**Refines:** [D-376](376-artwork-is-always-the-biggest-available-never-a-small-copy-it-is-embedded-too-and-a-new-lookup-replaces-earlier-sidecar-artwork.md).
**Supersedes:** none.
**Superseded in part by:** [D-417](417-an-old-picture-of-a-different-file-type-goes-to-the-trash-when-a-new-lookup-saves-its-replacement-and-stays-if-the-trash-refuses.md) (the old picture now goes to the Trash).
