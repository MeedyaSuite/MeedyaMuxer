# D-299 · Alpha build 79 may be packaged and published as a pre-release, on the same two conditions as builds 74 to 78

**Date:** 2026-12-09
**Status:** in force

**Question:** May the next build, alpha build 79, be built from the finished follow-up work and published as a pre-release? The owner answered: "proceed with next build - i approve".
**Answer:** Yes, for build 79 only, on the same terms as D-283, D-285, D-289, D-292 and D-295: once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem (lost data, a file saved wrong while reported as verified, a security hole, wrong results a user would see, a broken build or an app that cannot start), the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG and publish it as a GitHub pre-release. If either condition fails it stops and tells the owner. A test that already failed on the previous build for a recorded reason and is tracked does not by itself fail condition (a) and is named in the release notes. The scope is the follow-ups #484, #482, #474, #475 and #476 (the parts that are safe and testable), plus any other finished, reviewed work from this run. A build with only fixes raises the patch version (D-004), so it is 0.28.1 unless new functionality is added. This applies D-134, D-175, D-222, D-223, D-283, D-285, D-289, D-292 and D-295 and supersedes none.
**Rules out:** reusing this approval for build 80 or later; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`, no final release); publishing a build that is not notarised or whose checks failed.
**Where:** `docs/plans/run-plan.md` section 7, `docs/RELEASE_CHANNELS.md`, `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
