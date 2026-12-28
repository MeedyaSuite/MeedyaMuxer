# D-444 · Build 89 (0.37.0) is not published until the owner has tried the test builds; the owner checks the Live Activity on a macOS 27.3 Mac

**Date:** 2026-12-16
**Status:** in force

**Question:** May build 89 (Live Activity, the `src/apple` and `src/engine` folder split, the Dolby Vision 7 to 8.1 fix for files with PGS subtitle tracks) be published as an alpha pre-release once the full test suite and a final review are clean? And who checks the Live Activity on a real Mac running macOS 27.3 or later? (owner, 16 December 2026, answered with the question tool)
**Answer:** No publication yet. The owner will first try the two notarised test apps (normal and Plus, in `build/test/` of the main checkout, version 0.37.0 build 89). Publishing build 89 needs a new, explicit approval after that; D-435 and D-439 do not cover it. The owner will check the Live Activity themselves on a Mac running macOS 27.3 or later; until they report, its Settings switch stays off by default and the guide and release notes say it has not been seen on real hardware.
**Rules out:** opening a pull request into `alpha`, merging, tagging or publishing build 89 before the owner says so; turning the Live Activity switch on by default; claiming the Live Activity works before it has been seen on a 27.3 Mac.
**Where:** branch `b89` (head after D-443); test pair in the main checkout's `build/test/`; issue #15.
**Supersedes:** none.
**Refines:** [D-440](440-build-89-bundles-the-live-activity-and-a-platform-split-of-src-into-apple-and-engine-folders.md).
**Superseded in part by:** [D-458](458-build-89-is-skipped-and-never-published-build-90-carries-its-work-and-the-sing-along-work-and-is-tested-as-one.md) (build 89 is skipped; the timing now applies to build 90).
