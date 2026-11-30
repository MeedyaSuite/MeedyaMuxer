# D-029 · The APAC safety fix goes to main on its own, first

**Date:** 2026-11-30
**Status:** in force

**Question:** how should the fix for damaged APAC files reach main?
**Answer:** a small pull request with only the block that refuses such files, then the new features later.
**Rules out:** holding the safety fix until the feature branches are ready.
**Where:** pull request #61.
**Supersedes:** nothing.

**Issue:** [#59](https://github.com/MeedyaSuite/MacRemuxHelper/issues/59)
