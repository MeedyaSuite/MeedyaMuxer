# D-138 · The previous build in `build/release/` is replaced only after it is published as a pre-release, or the owner agreed to discard it

**Date:** 2026-12-04
**Status:** in force

**Question:** D-137 says a new build replaces the older one in `build/release/`. What if the older build was never published and is the only copy of its notarised files? (found by the Opus review of the resizable-sheets branch, 4 December 2026)
**Answer:** Before the older build's files in the main checkout's `build/release/` are replaced, check that it is safe: either it has been published as a GitHub pre-release (check with `gh release view <tag>` and compare the SHA-256 of the DMG, and of the ZIP if present, with the local files), or it is a NOT NOTARISED build and the owner agreed it can be discarded. In any other case the older build stays in `build/release/` under its own file names (the file names carry the version and build number, so the two builds do not collide) until it has been published. The source commit can rebuild the app, but it cannot recreate the notarisation tickets and the stapled files, so an unpublished notarised build is the only good copy. Nothing is replaced when the check cannot be made (no network, release not found, checksum differs): keep both and report it.
**Rules out:** replacing an unpublished notarised build by a newer one; trusting that a build was published without checking the release and its checksum.
**Where:** `docs/plans/run-plan.md` (rule 8 and section 7 step 5); `docs/plans/resume-guide.md` (release procedure); `README.md` (Build and publish a GitHub release); `docs/HANDOFF.md`.
**Supersedes:** nothing.
