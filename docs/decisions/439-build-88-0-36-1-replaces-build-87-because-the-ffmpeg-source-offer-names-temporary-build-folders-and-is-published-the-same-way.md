# D-439 · Build 88 (0.36.1) replaces build 87 because its FFmpeg source offer named temporary build folders; it is published the same way

**Date:** 2026-12-16
**Status:** in force

**Question:** Build 87's bundled FFmpeg source offer listed temporary build folders (`/private/tmp/ffmpeg-public-…`). The owner asked to remove them and rebuild. A build number or tag is never reused (A18), so the fixed app must be a new build. What happens to the fixed build? (owner, 16 December 2026, answered with the question tool: "Publish as build 88")
**Answer:** Build 88 (version 0.36.1) carries the same code as build 87 plus a corrected FFmpeg notices folder (FFmpeg-complete D-003: the configure line leaves out `--prefix` and the `-I` and `-L` paths). It is published on the same terms as D-435: pull request into `alpha`, merge, notarised and stapled DMG, GitHub pre-release tagged `v0.36.1-build88-alpha`. Build 87 stays published, its release notes get one line saying build 88 replaces it, and nothing is deleted. The FFmpeg programs are the same files as in build 87; the program's own `ffmpeg -version` banner still shows the temporary folders (FFmpeg-complete D-003) and goes away only when FFmpeg is next built with a neutral prefix.
**Rules out:** deleting the build 87 release or tag; reusing build number 87; reusing this approval for build 89 or later; any move beyond `alpha`; publishing the Plus copy.
**Where:** `BuildApp.command` (version and build number), the FFmpeg-complete archive `Build Infrastructure/Staging/FFmpeg-complete-public/20261216T-notices-fix/`.
**Supersedes:** none.
**Refines:** [D-435](435-the-next-build-may-be-published-as-an-alpha-pre-release-once-its-checks-pass.md).
