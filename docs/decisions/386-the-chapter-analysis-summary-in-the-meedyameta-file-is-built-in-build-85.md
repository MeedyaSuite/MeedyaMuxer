# D-386 · The chapter analysis summary in the .meedyameta file is built in build 85

**Date:** 2026-12-13
**Status:** in force

**Question:** D-348 keeps a compact summary of the chapter analysis in the file's .meedyameta entry and says "build 85 by default". Build 85 or build 86?
**Answer:** Owner's answer, 13 December 2026: "Build 85" (the planner recommended build 86; the owner chose 85). The shared reading and writing code goes first into MeedyaSuite-core with the spec change and shared test vectors (D-252, D-307); the app then uses it. Everything else in D-348 stands.
**Rules out:** leaving it to build 86; a second copy of the payload code inside the app.
**Where:** build 85, package P11; `docs/specs/meedyameta.md`, MeedyaSuite-core, `src/meedyameta*.py`, `src/chapter_signals.py`; GitHub #539.
**Refines:** [D-348](348-chapter-analysis-is-kept-in-the-meedyameta-file-as-an-opaque-payload-that-only-meedyasuite-products-read.md).
**Supersedes:** none.
**Refined by:** [D-388](388-the-chapter-analysis-block-is-compressed-and-the-metadata-spec-is-amended-to-allow-it.md) (the block format).
