# D-252 · The .meedyameta format has one specification and shared test vectors, with a small reader per language, and MeedyaMuxer's starts now in Python 3.9

**Date:** 2026-12-07
**Status:** in force

**Question:** One shared program for the sidecar, or one per language with shared tests? (owner question Q5)
**Answer:** Owner decision of 7 December 2026: one specification, one JSON Schema and one shared set of test vectors are the single source of truth; each platform has one small reader and writer that must give every expected outcome in the vectors (Rust in MeedyaSuite-core for MeedyaDL and MeedyaManager, Python in MeedyaMuxer, Swift later in core's binding for the Swift apps). MeedyaMuxer starts now with `src/meedyameta.py` under `/usr/bin/python3` 3.9 and the standard library only. Applied from the plan: MeedyaMuxer's Swift app never parses a sidecar itself; it asks the worker, as it does for pictures and probes. MeedyaMuxer moves to core's program when core ships a Swift binding.
**Rules out:** waiting for core before MeedyaMuxer can start; a second, MeedyaMuxer-only format; third-party Python packages in the worker; the Swift app parsing `.meedyameta` itself.
**Where:** `docs/specs/meedyameta.md` section 22; `tests/vectors/meedyameta/` and `tools/check_meedyameta_vectors.py`; reader and writer not built yet ([#408](https://github.com/MeedyaSuite/MacRemuxHelper/issues/408), tests [#409](https://github.com/MeedyaSuite/MacRemuxHelper/issues/409)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
