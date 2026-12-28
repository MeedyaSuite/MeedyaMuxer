# D-528 · While a queue runs, Trim... and Chapters... are allowed for files the running job is not using

**Date:** 2026-12-24
**Status:** in force

**Question:** Today Trim... and Chapters... are blocked while the queue runs. Should they be?
**Answer:** Allowed for files the running job is not using, with careful file-claim tests so a running job's file is never changed under it (owner, 24 December 2026).
**Rules out:** Editing a file the running job is reading or writing; allowing it without the claim tests.
**Where:** Not yet implemented; see the issue named below.
**Supersedes:** none.
**Related:** D-355.

**Issue:** [#691](https://github.com/MeedyaSuite/MeedyaMuxer/issues/691)
