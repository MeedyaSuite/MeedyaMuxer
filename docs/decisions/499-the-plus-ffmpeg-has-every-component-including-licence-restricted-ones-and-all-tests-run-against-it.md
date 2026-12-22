# D-499 · The Plus FFmpeg has every component, licence-restricted ones included, and all tests run against it

**Date:** 2026-12-22
**Status:** in force

**Question:** The test suite skipped tests because the FFmpeg used had no `zscale` (libzimg). Which FFmpeg should tests use, and what should the private "Plus" build's FFmpeg contain?
**Answer:** The private MeedyaMuxer Plus build's FFmpeg must contain every FFmpeg component that can be built in, including licence-restricted ones (libzimg/`zscale`, FDK AAC and any others). It is for internal testing only and is never published. All tests, and every internal test build, run against that FFmpeg, so that a missing component never makes a test skip silently. The standard (published) app keeps its own licence-clean FFmpeg unchanged.
**Rules out:** testing against the Homebrew `ffmpeg` or the standard app's FFmpeg when the Plus FFmpeg is available; treating a component missing from the Plus FFmpeg as normal; publishing the Plus copy or its FFmpeg.
**Where:** `tools/run-all-tests.zsh` (tests use the Plus FFmpeg); the Plus FFmpeg build scripts and `BuildApp.command` (the Plus copy). A Plus FFmpeg that still lacks components is tracked as a GitHub issue.
**Refines:** [D-333](333-every-build-also-makes-a-private-meedyamuxer-plus-copy-that-is-never-published.md), [D-436](436-the-plus-apps-bundled-ffmpeg-is-the-private-fdk-pair-when-present.md)
**Supersedes:** none.
**Refined by:** [D-500](500-the-plus-ffmpeg-also-includes-libass-libbluray-and-srt-and-the-same-rule-binds-meedyaconverter.md) (libass, libbluray and SRT are in too).
