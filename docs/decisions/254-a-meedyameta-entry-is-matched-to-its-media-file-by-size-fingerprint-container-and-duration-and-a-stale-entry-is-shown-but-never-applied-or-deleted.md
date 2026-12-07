# D-254 · A .meedyameta entry is matched to its media file by size, fingerprint, container and duration, and a stale entry is shown but never applied or deleted

**Date:** 2026-12-07
**Status:** in force

**Question:** How does a reader know which media file an entry describes? (plan item S2, adapted to D-248)
**Answer:** Applied from the owner's principles, not asked. "Same file" needs equal container, size and fingerprint, durations within 1,000,000 ns (probes round differently) and, where both are present, equal whole-file SHA-256; the name may differ (shown, and updated by a writer). The modification date is never used. "Same content in another wrapper" needs a content digest of the same algorithm on both sides, and is offered, not applied, except when the app made the file in the same job. An entry with the same name and container that matches neither is stale: shown as describing another version, nothing applied, nothing deleted; the person may attach or remove it. The fingerprint `sha256-ht4m` is SHA-256 over the size (64-bit big-endian) and the whole file up to 8 MiB, else its first and last 4 MiB.
**Rules out:** matching by name or date alone; applying a stale entry; deleting a stale entry without the person.
**Where:** `docs/specs/meedyameta.md` sections 6.2, 6.3 and 14; vectors (matching cases, fingerprints); portable content digest deferred ([#425](https://github.com/MeedyaSuite/MacRemuxHelper/issues/425)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
