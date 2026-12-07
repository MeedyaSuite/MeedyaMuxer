# D-260 · The .meedyameta format replaces MeedyaSuite-core's unused .meedya.json sidecar, whose files are read and kept

**Date:** 2026-12-07
**Status:** in force

**Question:** There is an earlier, unused sidecar in MeedyaSuite-core (`<name>.meedya.json`). Are there two formats? (plan item S8)
**Answer:** Applied from "one source of truth per job", not asked. One format: `.meedyameta`. Core's `.meedya.json` (core issue #57, used by no app) is replaced; its DJ-oriented payload is carried into `.meedyameta` as an extension or a defined section by core; existing `.meedya.json` files are read and kept and never deleted without the person. MeedyaMuxer writes no `.meedya.json`.
**Rules out:** two sidecar formats in the suite; deleting `.meedya.json` files.
**Where:** handoff issue in MeedyaSuite-core; `docs/specs/meedyameta.md` section 13.2.
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
