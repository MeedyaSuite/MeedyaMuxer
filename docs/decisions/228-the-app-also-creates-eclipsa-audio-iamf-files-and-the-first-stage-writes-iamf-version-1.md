# D-228 · The app also creates Eclipsa Audio (IAMF) files, and the first stage writes IAMF version 1

**Date:** 2026-12-06
**Status:** in force

**Question:** Should the app only recognise and copy Eclipsa Audio (IAMF) files, or also create them? (owner, 6 December 2026, #345)
**Answer:** The app should also CREATE Eclipsa Audio (IAMF) files, not only recognise and copy them. The first stage writes IAMF version 1 output.
**Rules out:** Staying read-and-copy only. Shipping any Fraunhofer FDK AAC code (D-117): the licence check on 6 December 2026 found IAMF can be made with FFmpeg and checked with a libiamf build with AAC disabled, so no FDK code ships; iamf-tools always compiles FDK and is for developer machines only.
**Where:** Not yet implemented; to be built under #345 (study: docs/plans/spatial-to-iamf-feasibility.md).
**Supersedes:** nothing.

**Issue:** [#345](https://github.com/MeedyaSuite/MacRemuxHelper/issues/345)
