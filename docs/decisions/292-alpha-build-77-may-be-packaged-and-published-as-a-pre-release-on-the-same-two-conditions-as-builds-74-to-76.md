# D-292 · Alpha build 77 may be packaged and published as a pre-release, on the same two conditions as builds 74 to 76

**Date:** 2026-12-08
**Status:** in force

**Question:** May alpha build 77 be packaged and published as a pre-release, and may it take on any and all work that can be done in this run? The owner answered: "proceed with 467-469, 471. I also approve build 77, which should take on any/all work we can do in this run, not just the aforementioned issues. Do them autonomously, surfacing any clarifications, questions and decisions as Claude Questions as early as possible."
**Answer:** Yes, for build 77 only, on the same terms as D-283, D-285 and D-289: once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem (lost data, a file saved wrong while reported as verified, a security hole, wrong results a user would see, a broken build or an app that cannot start), the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG and publish it as a GitHub pre-release. If either condition fails it stops and tells the owner. A test that already failed on the previous build for a recorded reason and is tracked does not by itself fail condition (a) and is named in the release notes. The scope is #467, #468, #469 and #471 plus any other finished, reviewed work from this run; owner questions are asked together and early. This applies D-134, D-175, D-222, D-223, D-283, D-285 and D-289 and supersedes none.
**Rules out:** reusing this approval for build 78 or later; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`, no final release); publishing a build that is not notarised or whose checks failed.
**Where:** `docs/plans/run-plan.md` section 7, `docs/RELEASE_CHANNELS.md`, `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
