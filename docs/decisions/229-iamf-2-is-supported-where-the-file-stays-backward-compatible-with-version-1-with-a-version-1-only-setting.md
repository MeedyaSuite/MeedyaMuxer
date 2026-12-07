# D-229 · IAMF 2.0 is supported where the file stays natively backward compatible with version 1, with a setting for version-1-only output

**Date:** 2026-12-06
**Status:** in force

**Question:** Should IAMF 2.0 output be supported, and what about converting Apple Spatial Audio to Eclipsa? (owner, 6 December 2026, #350)
**Answer:** IAMF 2.0 is supported now where the file stays natively backward compatible with version 1, meaning it carries a version-1 fallback mix. A setting offers version-1-only output. Apple Spatial Audio to Eclipsa conversion is kept on the desirables list for MeedyaMuxer, MeedyaConverter and other MeedyaSuite apps.
**Rules out:** IAMF 2.0 files with no version-1 fallback mix; dropping the Apple Spatial Audio conversion from the desirables list.
**Where:** Not yet implemented; to be built under #350 (study: docs/plans/iamf2-and-apple-spatial.md).
**Supersedes:** nothing.

**Issue:** [#350](https://github.com/MeedyaSuite/MacRemuxHelper/issues/350)
