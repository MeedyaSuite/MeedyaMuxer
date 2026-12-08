# D-285 · Alpha build 75 may be packaged and published as a pre-release, on the same two conditions as build 74

**Date:** 2026-12-07
**Status:** in force

**Question:** May alpha build 75 be packaged and published as a pre-release? The owner answered: "I approve the build 75 packaging a release as a pre-release."
**Answer:** Yes, for build 75 only, on the same terms as build 74 (D-283), which the owner's wording is read as repeating: once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem (lost data, a security hole, wrong results a user would see, or a broken build), the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG and publish it as a GitHub pre-release. If either condition fails it stops and tells the owner. A test that already fails on the previous build for a recorded reason and is tracked (today only the `aud` case, #364) does not by itself fail condition (a), and is named in the release notes. This applies D-134, D-175, D-222, D-223 and D-283 and supersedes none.
**Rules out:** reusing this approval for build 76 or later; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`, no final release); publishing a build that is not notarised or whose checks failed.
**Where:** the release steps in `docs/plans/run-plan.md` section 7 and `docs/RELEASE_CHANNELS.md`; `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
