# D-435 · The next build (0.36.0, build 87) may be published as an alpha pre-release once its checks pass

**Date:** 2026-12-16
**Status:** in force

**Question:** The owner wrote "i then approve the release of the next build with these (and any other worthwhile changes you can make overnight)". Which release channel, and what does it cover? (owner, 16 December 2026, answered with the question tool: "Alpha pre-release")
**Answer:** For this build only (0.36.0, build 87): once (a) the full test suite passes and (b) the independent Opus reviews find no serious problem, the assistant may open the pull request from the working branch into `alpha`, merge it, build the notarised and stapled DMG from the merged `alpha` commit and publish it as a GitHub pre-release tagged `v0.36.0-build87-alpha` (D-175). The content is everything on the working branches that carry builds 85 to 87: chapter and IAMF work, Dolby Vision 7 to 8.1 conversion (D-429, D-431), the app's own LGPL FFmpeg (D-432 to D-434), the private Plus FFmpeg pair (D-436) and the overnight fixes. The owner has no real Dolby Vision profile 7 file; the release notes say plainly that profile 7 was tried only on synthetic files.
**Rules out:** reusing this approval for build 88 or later; any move to `beta`, `release-candidate` or `main`; publishing the Plus copy (D-333); publishing anything that is not notarised or whose checks failed; publishing the bundled FFmpeg beyond what D-403 allows.
**Where:** `docs/HANDOFF.md`, `docs/RELEASE_CHANNELS.md`, `tools/publish_release.zsh`.
**Supersedes:** none.
**Refines:** [D-175](175-main-is-published-as-a-full-public-release-by-default-and-alpha-beta-release-candidate-and-working-branches-as-pre-releases.md), [D-303](303-alpha-build-80-may-be-packaged-and-published-as-a-pre-release-on-the-same-two-conditions-as-builds-74-to-79.md) (same shape of approval, new build).
