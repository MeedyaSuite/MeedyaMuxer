# D-333 · Every build also makes a private "MeedyaMuxer Plus" copy that is never published

**Date:** 2026-12-11
**Status:** in force

**Question:** Can local builds containing FDK AAC and other libraries that may not be distributed be kept for internal testing?
**Answer:** Yes, as a standing rule for this repository: every new build makes two copies, the normal one and the "plus" one, kept in `build/release/MeedyaMuxerPlus/`. Only the latest plus copy is kept. It is never pushed to GitHub or published anywhere.
**Rules out:** publishing, uploading or packaging a plus copy; keeping older plus copies.
**Where:** `BuildApp.command` (makes it after a standard build), `tools/make_dmg.zsh` (refuses an app with FDK), the release procedure in `docs/plans/run-plan.md` section 7. Today the only such library is FDK AAC.
**Refines:** [D-117](117-the-app-offers-no-fdk-aac-and-keeps-apples-aac-encoder.md)
**Supersedes:** none.
**Refined by:** [D-383](383-internal-test-builds-go-in-build-test-and-are-always-notarised.md) (internal test copies go in `build/test/` and are always notarised). Also refined by [D-499](499-the-plus-ffmpeg-has-every-component-including-licence-restricted-ones-and-all-tests-run-against-it.md) (the Plus FFmpeg has every component and all tests run against it).
