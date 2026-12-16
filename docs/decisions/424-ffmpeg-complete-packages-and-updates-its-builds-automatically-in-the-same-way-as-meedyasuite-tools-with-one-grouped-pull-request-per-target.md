# D-424 · FFmpeg-complete packages and updates its builds automatically in the same way as MeedyaSuite-tools, with one grouped pull request per target

**Date:** 2026-12-15
**Status:** in force

**Question:** How should the Plus FFmpeg be kept current?
**Answer:** Owner's direction, 15 December 2026: set up FFmpeg-complete to package and update builds automatically, in the same way as MeedyaSuite-tools' Populate Tools workflow and versions.json: scheduled upstream checks, one grouped update pull request per target ([D-406](406-dependency-and-security-updates-arrive-as-one-grouped-pull-request-per-target-so-they-cannot-race-each-other-at-merge-time-a-standing-rule-for-every-repository.md)), build checks that refuse a bad build, and a release with checksum. Nothing merges or publishes by itself; the owner approves each release. Credits and notices are published with each build for the Credits page ([D-409](409-the-credits-page-becomes-credits-and-licences-lists-every-notices-folder-the-build-makes-a-test-enforces-it-the-about-window-points-to-it-and-a-release-build-will-not-bundle-the-analysis-helper-without-its-libraries-notices.md)).
**Rules out:** one pull request per library; automatic merge or publication; an unsafe self-hosted runner.
**Where:** FFmpeg-complete issue 10; MeedyaSuite-tools issues 32 to 36.
**Refines:** none.
**Supersedes:** none.
