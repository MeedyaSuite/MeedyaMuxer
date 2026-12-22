# D-503 · FFmpeg-complete watches for FFmpeg releases and builds every platform automatically; apps fetch from it

**Date:** 2026-12-22
**Status:** in force

**Question:** Should the full FFmpeg builds be made by hand, or automatically?
**Answer:** FFmpeg-complete checks for new FFmpeg releases (and updated component libraries) for each platform and, when one appears, automatically builds the matching packages for each platform: the FULL build with ALL components (D-499 to D-502), and the licence-clean public build that published apps use. Each affiliated MeedyaSuite app then fetches the build it needs from FFmpeg-complete when it packages: internal test/QA builds take the full build; published builds take only the licence-clean one. The full builds stay private to the owner and are never bundled in anything published.
**Rules out:** each app building its own FFmpeg for packaging; a published app taking the full build; making the full builds reachable by anyone but the owner.
**Where:** FFmpeg-complete issue #10 (update workflow, already in its plan like MeedyaSuite-tools), the apps' build scripts (for example `BuildApp.command` here) once it exists. Until then the manual recipe `tools/build-plus-ffmpeg.zsh` is used.
**Refines:** [D-502](502-ffmpeg-complete-is-the-private-home-of-the-full-ffmpeg-builds-for-every-platform.md)
**Supersedes:** none. Refined by [D-504](504-ffmpeg-complete-and-its-releases-are-fully-automated-and-never-more-than-7-days-behind.md) (fully automated, at most 7 days behind).
