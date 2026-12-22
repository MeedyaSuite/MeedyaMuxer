# D-501 · Every internal QA build of every MeedyaSuite product carries every FFmpeg component, now and in future

**Date:** 2026-12-22
**Status:** in force

**Question:** Does the "every component" rule for the Plus FFmpeg cover only what exists today and only MeedyaMuxer?
**Answer:** No. The Plus FFmpeg includes ALL FFmpeg external component libraries that can be built for the platform, regardless of licence and regardless of current usage, now and in future: when FFmpeg gains a new component, or one becomes buildable, it is added. The same holds for the internal test/QA builds of MeedyaConverter, MeedyaSubtitler, MeedyaPlayer, MeedyaManager and any other similar affiliated MeedyaSuite product. Such builds are never published or redistributed; the published apps keep licence-clean FFmpegs. Anything that cannot be built is listed with its concrete reason (proprietary SDK, missing hardware, no static build), never skipped silently or for being unused.
**Rules out:** leaving a buildable component out because it is unused today or its licence is restrictive; publishing any internal QA build.
**Where:** `tools/build-plus-ffmpeg.zsh` and its build record (included / not-buildable lists); a stipulation issue in each sibling repository.
**Refines:** [D-499](499-the-plus-ffmpeg-has-every-component-including-licence-restricted-ones-and-all-tests-run-against-it.md), [D-500](500-the-plus-ffmpeg-also-includes-libass-libbluray-and-srt-and-the-same-rule-binds-meedyaconverter.md)
**Supersedes:** none.
**Refined by:** [D-502](502-ffmpeg-complete-is-the-private-home-of-the-full-ffmpeg-builds-for-every-platform.md) (the builds live in FFmpeg-complete).
