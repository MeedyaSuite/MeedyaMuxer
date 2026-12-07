# D-134 · Notarised builds that pass their checks are published as GitHub pre-releases

**Date:** 2026-12-03
**Status:** in force

**Question:** No GitHub release had been posted since v0.5.0 (24 November 2026), so people could not download newer builds. May a finished build be posted without asking each time? (owner, 3 December 2026)
**Answer:** Owner answer of 3 December 2026. Every notarised build that passes its checks is published automatically as a GitHub PRE-RELEASE (marked not final) on the private repository MeedyaSuite/MacRemuxHelper. The tag is `v<version>-build<N>` and points at the exact source commit the build was made from (a commit on the working branch, not `main`). The release carries the ZIP, its `.sha256` file, the notarisation record and plain-English notes: what is new, the checks run, what was not tested, and the source commit. A build that is NOT NOTARISED is never published. The first one is v0.21.0-build68 (https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.21.0-build68, source commit a195d77d0d5af01b9cd27bebcc38cc0960ecc08a, ZIP SHA-256 9ab3cbb7fa2244444f49a9a1e49df159c0b2ca178bcd6b5e730f78a72b594061). After publishing, the asset is downloaded again and its SHA-256 compared.
**Rules out:** publishing a build that is not notarised; publishing a build whose checks failed; tagging a commit other than the one the build came from. **Not covered, still needs the owner's approval each time:** a final (non-pre) release, a tag on `main`, `alpha`, `beta` or `release-candidate`, making the repository public, and deleting releases or tags.
**Where:** a manual step with `gh release create` (no script publishes yet); procedure in README "Build and publish a GitHub release", `docs/plans/run-plan.md` section 7, `docs/plans/resume-guide.md`.
**Supersedes:** nothing.
**Superseded in part by:** [D-175](175-main-is-published-as-a-full-public-release-by-default-and-alpha-beta-release-candidate-and-working-branches-as-pre-releases.md) (its tag sentence and its "not covered" list, see D-175); D-135 (its sentence that the release carries the ZIP, its `.sha256` file and the notarisation record: the published assets are now the DMG and its `.sha256` file; everything else in this decision stands)

**Issue:** [#291](https://github.com/MeedyaSuite/MacRemuxHelper/issues/291)
