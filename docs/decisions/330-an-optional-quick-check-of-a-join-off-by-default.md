# D-330 · An optional quick check of a join, off by default

**Date:** 2026-12-10
**Status:** in force

**Question:** After the repeated reads are removed, one full check of the finished file remains. Should there also be an optional quick check that only looks around the join points and the end?
**Answer:** Yes, as a setting that is off by default ("Add it as a setting, off"). The Run Log says when a file was only partly checked. The full check stays the default.
**Rules out:** the quick check being the default, or being used without the Run Log saying so.
**Where:** build 82.
**Supersedes:** D-093, in part: its rule that no comparison of hashes is weakened, for joins where the user turns this setting on. Everything else in D-093 stands.

**Issue:** [#519](https://github.com/MeedyaSuite/MeedyaMuxer/issues/519)
