# D-004 · A build that adds functionality raises the minor version

**Date:** 2026-11-29
**Status:** in force

**Question:** which version number should a build with new functionality carry?
**Answer:** a higher minor version. The owner asked for this for the build adding
Joining sections and audio conversion (0.7.0), and earlier raised the same point
for HDR conversion (0.6.0).
**Rules out:** releasing added functionality as a patch increment.
**Where:** `BuildApp.command` version strings. The rule is also stated in
`README.md` under the build instructions.
**Supersedes:** nothing.

**Issue:** [#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34)
