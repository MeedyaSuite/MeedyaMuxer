# D-256 · An item kept only in the .meedyameta file is still listed and approved as a loss, and its text says where it is kept

**Date:** 2026-12-07
**Status:** in force

**Question:** Does keeping something in the sidecar change the loss list? (plan item S4)
**Answer:** Applied from D-113, not asked. Every detail the output file cannot hold is still one listed item, approved as today; when the `.meedyameta` entry keeps it, the item's text adds where (for example "Kept in Concert.meedyameta beside the file, not inside it."). The approval mechanics do not change. The entry's `losses` list records what the media file lacks, so every app knows the entry holds the only copy and must not drop it.
**Rules out:** hiding a loss because the sidecar keeps it; a separate approval flow for sidecar items.
**Where:** `docs/specs/meedyameta.md` section 12; `src/loss_items.py` text, not built yet ([#410](https://github.com/MeedyaSuite/MacRemuxHelper/issues/410)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
