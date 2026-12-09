# D-295 · Alpha build 78 may be packaged and published as a pre-release, on the same two conditions as builds 74 to 77

**Date:** 2026-12-08
**Status:** in force

**Question:** May the 3D work from the three-file review (#478, #479, #480, #481) be built now, and may alpha build 78 be packaged and published as a pre-release? The owner answered: "i approve this and the upcoming build 78".
**Answer:** Yes, for build 78 only, on the same terms as D-283, D-285, D-289 and D-292: once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem (lost data, a file saved wrong while reported as verified, a security hole, wrong results a user would see, a broken build or an app that cannot start), the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG and publish it as a GitHub pre-release. If either condition fails it stops and tells the owner. A test that already failed on the previous build for a recorded reason and is tracked does not by itself fail condition (a) and is named in the release notes. The scope is #478, #479, #480 (only if its planning step says it is safe and verifiable) and #481, plus any other finished, reviewed work from this run. New functionality raises the minor version (D-004). This applies D-134, D-175, D-222, D-223, D-283, D-285, D-289 and D-292 and supersedes none.
**Rules out:** reusing this approval for build 79 or later; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`, no final release); publishing a build that is not notarised or whose checks failed.
**Where:** `docs/plans/run-plan.md` section 7, `docs/RELEASE_CHANNELS.md`, `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
