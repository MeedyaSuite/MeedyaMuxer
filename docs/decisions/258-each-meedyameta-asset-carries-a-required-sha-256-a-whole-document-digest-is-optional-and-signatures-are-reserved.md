# D-258 · Each .meedyameta asset carries a required SHA-256, a whole-document digest is optional, and signatures are reserved

**Date:** 2026-12-07
**Status:** in force

**Question:** How is a damaged or edited sidecar detected, and are sidecars signed? (plan item S6)
**Answer:** Applied from the owner's principles, not asked. Every asset's key is the SHA-256 of its bytes and is checked before any use. `integrity.documentDigest` is optional: SHA-256 of the document without `integrity`, in the JSON Canonicalization Scheme; a mismatch is shown as "edited by hand or damaged" and the file is still read under the same rules. Signatures are reserved and not built, because a signature proves who wrote a file only with a key the reader trusts and the suite has no key plan; the parser must be safe without one anyway.
**Rules out:** treating a document digest as a security control; building signatures before a key plan exists.
**Where:** `docs/specs/meedyameta.md` section 14; signatures deferred ([#421](https://github.com/MeedyaSuite/MacRemuxHelper/issues/421)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
