# D-283 · For alpha build 74 only, the assistant may open the pull request, merge, build and publish overnight once two conditions hold

**Date:** 2026-12-07
**Status:** in force

**Question:** May the assistant take alpha build 74 from the working branch to a published pre-release overnight without waiting for the owner? The owner answered "Yes, go ahead."
**Answer:** Yes, for build 74 only. Once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem (lost data, a security hole, wrong results a user would see, or a broken build), the assistant may open the pull request `wip` to `alpha`, merge it, build the notarised DMG, and publish it as a GitHub pre-release. If either condition fails it stops and tells the owner. This APPLIES D-134 (notarised builds are published as pre-releases), D-175 (a build from `alpha` is a pre-release tagged `-alpha`), D-222 and D-223 (`wip` is the work branch; moving it on is the owner's approval): it uses them and supersedes none.
**Rules out:** reusing this approval for build 75 or any later build without a new answer from the owner; anything beyond the pre-release (no move to `beta`, `release-candidate` or `main`, no final release); publishing a build that is not notarised or whose checks failed.
**Where:** the build 74 release steps (`docs/plans/run-plan.md` section 7); `docs/HANDOFF.md`.
**Supersedes:** none.

**Issue:** [#440](https://github.com/MeedyaSuite/MacRemuxHelper/issues/440)
