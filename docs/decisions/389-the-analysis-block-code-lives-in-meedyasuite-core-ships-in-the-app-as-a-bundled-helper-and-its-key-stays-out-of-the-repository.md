# D-389 · The analysis-block code lives in MeedyaSuite-core, ships in the app as a bundled helper, and its key stays out of the repository

**Date:** 2026-12-13
**Status:** in force

**Question:** How does MeedyaMuxer (whose worker is Python that can only use what ships with macOS) use core's shared code for the block, where is its key kept, and may the core work be pushed?
**Answer:** Owner's answers, 13 December 2026. (1) "Surely the helper problem is best as it still means we use the same core which only needs to be amended once ... But can we ship it within the single .dmg/.app?": a small helper program built from MeedyaSuite-core's Rust code is bundled inside the app (in `Contents/MacOS`, signed with the hardened runtime and notarised with the app, like the other bundled tools), and the Python worker calls it; the app carries no copy of the block code. (2) The key is kept OUTSIDE the public repository and added when each app is built; core's public tests use a test key; losing the key costs a rescan, never data. (3) The core work is prepared in a separate clone, reviewed independently, and then pushed to the `feature/work-in-progress` branch of MeedyaSuite-core only: no pull request and no merge, and the owner's local core checkout is never touched.
**Rules out:** a pinned copy of the block code inside the app; the key in any public repository; a push to any core branch other than `feature/work-in-progress`; touching the owner's local core checkout.
**Where:** MeedyaSuite-core (new crate and Python reference, shared test vectors); `BuildApp.command` (builds and signs the helper); `src/chapter_summary.py`, `src/meedyameta*.py`; GitHub #539.
**Refines:** [D-348](348-chapter-analysis-is-kept-in-the-meedyameta-file-as-an-opaque-payload-that-only-meedyasuite-products-read.md), [D-307](307-encoding-decoding-and-conversion-logic-is-built-once-in-meedyasuite-core-where-possible-and-the-apps-use-that-one-implementation.md).
**Supersedes:** none.
