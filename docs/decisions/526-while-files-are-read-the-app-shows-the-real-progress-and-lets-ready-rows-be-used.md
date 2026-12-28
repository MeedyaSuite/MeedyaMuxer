# D-526 · While files are being read, show real progress, mark rows ready as they finish and offer Stop Reading

**Date:** 2026-12-24
**Status:** in force

**Question:** When many files are added they are read one after another and the app only shows a general wait. What should the person see?
**Answer:** The real line 'Reading X (3 of 20)'; each row is marked ready as it finishes and can be used while others still read; and a 'Stop Reading' button (owner, 24 December 2026).
**Rules out:** A wait with no progress; locking the whole list until every file is read; no way to stop.
**Where:** Not yet implemented; see the issue named below.
**Supersedes:** none.
**Related:** D-146, D-298.

**Issue:** [#689](https://github.com/MeedyaSuite/MeedyaMuxer/issues/689)
