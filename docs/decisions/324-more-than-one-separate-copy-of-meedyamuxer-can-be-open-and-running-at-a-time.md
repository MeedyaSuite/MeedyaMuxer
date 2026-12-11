# D-324 · More than one separate copy of MeedyaMuxer can be open and running at a time

**Date:** 2026-12-10
**Status:** in force

**Question:** Can multiple instances of MeedyaMuxer be open and running at once, and in what form?
**Answer:** The owner chose truly separate app copies (not one app running two jobs), in a quick build 82. Safeguards must stop two copies working on the same file or settings at once.
**Rules out:** meeting this only by adding jobs while one queue runs.
**Where:** build 82.
**Supersedes:** none.

**Issue:** [#513](https://github.com/MeedyaSuite/MeedyaMuxer/issues/513)
