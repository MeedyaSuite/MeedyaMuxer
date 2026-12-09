# D-303 · Alpha build 80 may be packaged and published as a pre-release, on the same two conditions as builds 74 to 79

**Date:** 2026-12-09
**Status:** in force

**Question:** May alpha build 80, which ships the picture-subtitle (OCR) clean-up work and the fixes found while it was prepared, be built and published as a pre-release? The owner answered "Yes, build 80 approved" to a question that named the version (0.29.0), the contents, and the checks that come first (full test suite, an independent Opus review, and a check of the Apple notarisation login).
**Answer:** Yes, for build 80 only, on the same terms as D-299: once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem, the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG and publish it as a GitHub pre-release. The scope is the OCR clean-up (D-300, D-302), the CEA caption frame-rate fix, episode number 0 in library packages, typed TheTVDB episode links, and the version and build line at the top of each job log. New functionality raises the minor version (D-004), so the version is 0.29.0. This applies D-134, D-175, D-222, D-223 and D-299 and supersedes none.
**Rules out:** reusing this approval for build 81 or later; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`); publishing a build that is not notarised or whose checks failed.
**Where:** `docs/plans/run-plan.md` section 7, `docs/RELEASE_CHANNELS.md`, `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
