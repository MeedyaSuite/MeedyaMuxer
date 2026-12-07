# D-261 · The normative .meedyameta specification belongs in MeedyaSuite-specs, and MeedyaMuxer holds the draft until it is handed over

**Date:** 2026-12-07
**Status:** in force

**Question:** Where does the specification live? (plan item S9)
**Answer:** Applied from specs D-001 and the specs README, not asked. The home of the normative specification, schema and examples is the MeedyaSuite-specs repository (it exists on GitHub; the local folder on this machine is empty). Until it is handed over on a branch there (the pull request and its merge wait for the owner), the draft in MeedyaMuxer's `docs/specs/` is normative for MeedyaMuxer. After hand-over MeedyaMuxer keeps only a commit-pinned copy of the schema and vectors and `docs/meedyameta-integration.md`, never its own version of the rules. Whether shared test vectors count as specification data under specs D-001 is the specs repository's question; if not, they move to core.
**Rules out:** two live copies of the rules; MeedyaMuxer changing the format on its own after hand-over.
**Where:** `docs/specs/README.md`; hand-over is part of [#407](https://github.com/MeedyaSuite/MacRemuxHelper/issues/407).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
