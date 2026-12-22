# D-504 · FFmpeg-complete and its releases are fully automated and never more than 7 days behind

**Date:** 2026-12-22
**Status:** in force

**Question:** How current should the FFmpeg-complete builds be, and how much of it is automatic?
**Answer:** The whole of FFmpeg-complete is fully automated: update checks, building every platform's package with ALL components, and publishing its releases (private, per D-502). The builds are always up to date, at most 7 days behind a new FFmpeg release or an updated component library. Affiliated MeedyaSuite apps fetch from it when they package (D-503).
**Rules out:** hand-made builds as the normal route; a build left more than 7 days behind without a tracked reason.
**Where:** FFmpeg-complete issue #10 (update workflow). A failed or late automatic build must raise an issue, not stay silent.
**Refines:** [D-503](503-ffmpeg-complete-watches-for-ffmpeg-releases-and-builds-every-platform-automatically-and-apps-fetch-from-it.md)
**Supersedes:** none.
**Superseded in part by:** [D-505](505-ffmpeg-complete-builds-wait-at-least-7-days-after-a-release-and-are-made-within-30-days.md) (the timing: 7 to 30 days after a release, not "within 7").
