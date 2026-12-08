# D-289 · Alpha build 76 may be packaged and published as a pre-release, on the same two conditions as builds 74 and 75

**Date:** 2026-12-08
**Status:** in force

**Question:** May alpha build 76 be packaged and published as a pre-release? The owner answered: "I approve build 76."
**Answer:** Yes, for build 76 only, on the same terms as D-283 and D-285: once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem (lost data, a file saved wrong while reported as verified, a security hole, wrong results a user would see, a broken build or an app that cannot start), the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG and publish it as a GitHub pre-release. If either condition fails it stops and tells the owner. A test that already failed on the previous build for a recorded reason and is tracked does not by itself fail condition (a) and is named in the release notes. This applies D-134, D-175, D-222, D-223, D-283 and D-285 and supersedes none.
**Rules out:** reusing this approval for build 77 or later; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`, no final release); publishing a build that is not notarised or whose checks failed.
**Where:** `docs/plans/run-plan.md` section 7, `docs/RELEASE_CHANNELS.md`, `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
