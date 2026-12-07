# D-277 · .meedyameta compares tags by name only, sets no schema maximum on an item's size, and lets a writer drop integrity

**Date:** 2026-12-07
**Status:** in force

**Question:** Three small details of the `.meedyameta` file format were left open by the review of the first phase. (1) When two entries describe the same title, are their tags compared by name and origin ("standard"), or by name only? (2) Should the JSON Schema itself cap the size of one stored item, or only the reader's per-kind limits? (3) May a program that rewrites the file drop the optional checksum block (`integrity`)?
**Answer:** Decided from the owner's principles (flexible, safe), not asked again. (1) Tags are compared by **name only, ignoring letter case**; the same title is `matroska` in an MKV entry and `mp4-ilst` in an MP4 entry and must still compare. (2) The schema has **no maximum** on an asset's `bytes`; the per-kind ceilings in spec 15.1 and in the reader are the limit, and an item over its ceiling refuses only that item (vector g04), not the whole file. (3) A writer **may drop `integrity`** when it rewrites a file, because the digest no longer matches the new text.
**Rules out:** comparing the `standard` member for the "entries differ" note; a schema-level cap that would refuse a whole file for one oversized item; treating a dropped `integrity` block as damage.
**Where:** `docs/specs/meedyameta.md` sections 6.5, 15.1 and 17.3; `src/meedyameta.schema.json` and `docs/specs/meedyameta.schema.json` (no `maximum` on `bytes`); `_differences` in `src/meedyameta.py`.
**Supersedes:** nothing.

**Issues:** [#408](https://github.com/MeedyaSuite/MacRemuxHelper/issues/408), [#410](https://github.com/MeedyaSuite/MacRemuxHelper/issues/410)
