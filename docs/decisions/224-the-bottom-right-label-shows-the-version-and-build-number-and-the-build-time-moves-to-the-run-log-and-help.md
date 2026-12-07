# D-224 · The bottom-right label shows the version and build number; the build time moves to the Run Log and Help

**Date:** 2026-12-07
**Status:** in force

**Question:** The label at the bottom right of the window showed "v0.23.0 · build 20261206-192725", a build date and time, while the release, its tag, the DMG name and Sparkle's comparison number use the build number (72). What should it show? (owner, 7 December 2026: chose "Show 'v0.24.0 · build 72'; keep the time only in Help and the Run Log".)
**Answer:** The label shows `v<version> · build <build number>`, for example `v0.24.0 · build 72`, read from the app's own build number (CFBundleVersion). The date-time build ID is not on the label; it stays in the Run Log and in the app's About or Help text for support.
**Rules out:** a label that shows only the build time; a label that disagrees with the release tag or the DMG name; losing the build time altogether.
**Where:** the label in `src/MacRemuxHelperApp.swift`; the Run Log header; Help/About text; `tests/` (a test that the label shows the build number).
**Supersedes:** nothing.

**Issue:** [#384](https://github.com/MeedyaSuite/MacRemuxHelper/issues/384)
