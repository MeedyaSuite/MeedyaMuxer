# D-250 · Large items such as booklets and animated cover art are kept inside the one .meedyameta file within size limits that are settings with a fixed ceiling

**Date:** 2026-12-07
**Status:** in force

**Question:** How big may a `.meedyameta` file be, where do large items go, and what happens to an item that is too big? (owner question Q3)
**Answer:** Owner decision of 7 December 2026: every item is stored INSIDE the one file (base64 in the JSON), with limits large enough for PDF booklets, animated cover art (square and portrait, as Apple Music uses), still cover art (square and portrait) and other items. Starting limits, given by the owner and kept as Settings defaults: one still picture 32 MiB, one piece of animated art 128 MiB, one PDF booklet 128 MiB, one other item 64 MiB, the whole file 512 MiB. Applied from the owner's principles (safe default, a hard ceiling), not asked: each setting may be lowered or raised up to a fixed ceiling that no setting can pass, and every READER enforces the ceilings rather than its own settings, so a file written under any setting can be read by every app. Ceilings: still picture 50,000,000 bytes (the picture limit of D-129), animated art 256 MiB, PDF 256 MiB, other 128 MiB, whole file 1 GiB. The metadata part is fixed at 64 MiB. Readers stream and never load more than they need: asset data is skipped by position and decoded one item at a time, only when needed. An item over its limit is not stored; it is listed in `omitted` and, if the media also lacks it, as a loss before the job (D-256). Room is reserved for an external-folder mode later without changing the format (`assets[...].external`, a minor version).
**Rules out:** a folder of items beside the media in version 1.0; a packed ZIP-like file; limits a setting can raise without bound; a reader that loads every item into memory to read the tags.
**Where:** `docs/specs/meedyameta.md` sections 11, 15, 16 and 23; schema; generated oversized cases in `tests/vectors/meedyameta/index.json`; not built yet ([#408](https://github.com/MeedyaSuite/MacRemuxHelper/issues/408), [#413](https://github.com/MeedyaSuite/MacRemuxHelper/issues/413)); external mode deferred ([#423](https://github.com/MeedyaSuite/MacRemuxHelper/issues/423)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
