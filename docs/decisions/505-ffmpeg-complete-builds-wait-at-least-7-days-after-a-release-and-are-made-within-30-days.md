# D-505 · FFmpeg-complete builds wait at least 7 days after a release and are made within 30 days

**Date:** 2026-12-22
**Status:** in force

**Question:** D-504 said the builds are never more than 7 days behind a new release. What is the right timing?
**Answer:** A build is made no sooner than 7 days after a new FFmpeg release, or an updated component library, is first issued (a minimum wait of 7 days, so early faults and re-issued releases settle), and no later than 30 days after it (a maximum of 30 days). So at any time the newest builds are between 7 and 30 days after the upstream release, never fresher than 7 days and never older than 30. Everything else in D-504 stands: fully automated, all components, private, internal testing only.
**Rules out:** building on the day of a release; leaving a build more than 30 days behind without a tracked reason (a late build raises an issue).
**Where:** FFmpeg-complete issue #10 (update workflow).
**Refines:** [D-504](504-ffmpeg-complete-and-its-releases-are-fully-automated-and-never-more-than-7-days-behind.md)
**Supersedes:** the "never more than 7 days behind" part of [D-504](504-ffmpeg-complete-and-its-releases-are-fully-automated-and-never-more-than-7-days-behind.md).
