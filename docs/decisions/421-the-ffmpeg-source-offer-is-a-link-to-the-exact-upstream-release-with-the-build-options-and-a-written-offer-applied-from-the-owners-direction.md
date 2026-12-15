# D-421 · The FFmpeg source offer is a link to the exact upstream release, with the build options and a written offer

**Date:** 2026-12-15
**Status:** in force, subject to the licence check in the plan for the combined Plus FFmpeg

**Question:** The owner is happy to credit FFmpeg and asked: can its source code be made available by linking directly to the FFmpeg source code?
**Answer:** Owner's direction, 15 December 2026: yes. Where an app of ours ships our own FFmpeg, the Credits and Licences page names the exact version, links to that exact release on ffmpeg.org, lists the build options used, and states that the source is available on request. The source is unmodified; any patch we ever make is published too. No extra file is added to a release, so A17.2 (only the DMG and its checksum) stands. We keep our own copy of the source archive we built from.
**Rules out:** a separate source download in the release itself; shipping a modified FFmpeg without publishing the change.
**Where:** `src/Credits.html` and the build notes (to be written with the build); [D-403](403-ship-our-own-lgpl-ffmpeg-with-zimg-in-the-public-app-if-the-licence-rules-are-met-otherwise-only-in-the-private-plus-copy-with-credits-in-the-app.md); [D-409](409-the-credits-page-becomes-credits-and-licences-lists-every-notices-folder-the-build-makes-a-test-enforces-it-the-about-window-points-to-it-and-a-release-build-will-not-bundle-the-analysis-helper-without-its-libraries-notices.md).
**Refines:** D-403 (how the source offer is met).
**Supersedes:** none.
