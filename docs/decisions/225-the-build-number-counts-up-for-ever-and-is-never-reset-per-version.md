# D-225 · The build number counts up for ever and is never reset per version

**Date:** 2026-12-07
**Status:** in force

**Question:** Should the build number restart at 1 for each new version, or keep counting up? (owner, 7 December 2026, after an explanation of both conventions: chose "Keep counting up forever".)
**Answer:** The build number (CFBundleVersion, the number after "build" in tags and DMG names) counts up for ever across versions: build 72 is followed by 73, whatever the version. It is unique across all versions, so tags, DMG names, the window label (D-224) and Sparkle's update comparison can never disagree.
**Rules out:** resetting the build number when the major, minor or patch version changes. If a reset is ever wanted, the new number must include the version (for example 0.24.0.1), because Sparkle compares build numbers across versions and a bare 1 would look older than 71, so no update would be offered.
**Where:** `BuildApp.command` (CFBundleVersion); `docs/plans/run-plan.md` (version rule); `tools/publish_release.zsh` (tags).
**Supersedes:** nothing.

**Issue:** [#384](https://github.com/MeedyaSuite/MacRemuxHelper/issues/384)
