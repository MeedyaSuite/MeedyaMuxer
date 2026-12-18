# D-458 · Build 89 is skipped and never published; build 90 carries its work and the sing-along work, and is tested as one

**Date:** 2026-12-16
**Status:** in force

**Question:** Build 89 (folder split, Live Activity, Dolby Vision 7 fix) was waiting for the owner to try the test builds before being published, and build 90 (the sing-along subtitle text track and our own subtitle writer) was to follow only after 89 was published. Should 89 be skipped, with 90 replacing it? (owner, 16 December 2026, in chat: "can we not have build 90 now, with it superseding an unreleased build 89?" and, a moment later, "to allow for our internal testing of both in one")
**Answer:** Yes. Build 89 is never published. Build 90 is the next release and contains everything that was in 89 plus the sing-along work, so one internal test pair (the normal app and the private "Plus" copy, notarised, in `build/test/`) covers both. The version is 0.38.0, because it adds a feature; the build number is 90. Build numbers only count up (A18), so skipping the unpublished 89 breaks nothing. Publishing 90 still waits for the owner to try the test pair and approve it, as D-444 required for 89; the pre-approval in D-453 (which depended on 89 being published first) no longer applies.
**Rules out:** publishing 89 on its own; publishing 90 without the owner trying the test pair first; reusing the number 89 for anything else.
**Where:** `BuildApp.command` (`app_build`, `app_version`); branch `b90-sing`.
**Supersedes:** none of the files is replaced as a whole; it changes the timing set by [D-444](444-build-89-is-published-only-after-the-owner-has-tried-the-test-builds-and-the-owner-checks-the-live-activity-on-a-27-3-mac.md) (now about build 90) and ends the condition in [D-453](453-build-90-may-be-published-as-an-alpha-pre-release-once-build-89-is-published-and-its-checks-pass.md).
**Superseded in part by:** [D-474](474-build-90-is-skipped-and-never-published-build-91-carries-the-b90-sing-and-b91-crop-work-and-is-tested-as-one.md) (build 90 is skipped too; the build to test and publish is now build 91).
