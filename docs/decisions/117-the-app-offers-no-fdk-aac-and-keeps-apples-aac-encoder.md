# D-117 · The app offers no FDK AAC: Apple's AAC encoder only, and no FDK install or build flow

**Date:** 2026-12-02
**Status:** in force

**Question:** Should the app offer, on a user's request, to build the Fraunhofer FDK AAC encoder on their Mac (download the source, check it, compile it), given that the release cannot include it and Homebrew no longer installs it? (#226, owner question Q2, options a build on request, b show manual steps, c offer nothing)
**Answer:** (c). The owner decided on 2 December 2026: keep Apple's AAC encoder only. The release never contains FDK AAC (existing practice, D-095), and the app builds no FDK install, download or build flow: packages K1 and K2 of the plan are not built. The reasons on record: FDK AAC's licence keeps it out of Homebrew (the formula was disabled on 2026-09-13) and out of the release, and it carries no licence to the AAC patents.
**Rules out:** any "Set Up FDK AAC" button, `--setup-fdk` or `--remove-fdk` worker commands, pinned FDK sources, and the app downloading or compiling FDK on a user's Mac. It does not rule out the existing local-build route for the owner's private builds, and it does not remove the existing fallback to Apple's encoder. Whether the Settings → Audio wording "Fraunhofer FDK AAC (Default)" should change in a release build is left to #226's follow-up and is not decided here.
**Where:** nothing to build; `docs/plans/chapter-editor-and-release-items.md` section 4 and packages K1 and K2 are declined.
**Supersedes:** nothing.
**Refined by:** [D-384](384-aac-copies-use-fdk-true-vbr-at-the-setting-level-when-fdk-is-on-the-mac-and-apples-encoder-at-the-matching-level-when-not.md) (the AAC copy encoder and level).
**Refined by:** [D-593](593-ffmpegs-built-in-aac-encoder-is-the-last-resort-after-fdk-and-apples.md) (FFmpeg's built-in AAC encoder as the last resort).

**Issue:** [#226](https://github.com/MeedyaSuite/MacRemuxHelper/issues/226)
