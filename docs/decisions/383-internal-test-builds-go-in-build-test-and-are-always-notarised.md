# D-383 · Internal test builds go in `build/test/` and are always notarised

**Date:** 2026-12-13
**Status:** in force

**Question:** Where are internal test builds (the apps the owner tries before anything is published) put, and do they need to be notarised?
**Answer:** Owner's words, 13 December 2026: "going forward put all internal test builds (MeedyaMuxer and MeedyaMuxerPlus in build/test/ which should also be .gitignore(d) ... these internal testing builds should also always be notarised." So: every internal test build, the normal app and the private Plus copy (D-333), is placed in `build/test/`, and both are always Developer ID signed with a secure timestamp, notarised and stapled, so they open on the owner's Mac with no security warning. `build/` is already git-ignored (`/build/` in `.gitignore`), so `build/test/` is too. Nothing is published, uploaded or merged because a test build exists. Older test folders (`build/test-build84*`) are not moved or deleted without the owner's approval.
**Rules out:** un-notarised test copies as the normal hand-over; test copies in differently named folders under `build/`; publishing or uploading any test copy or any Plus copy.
**Where:** `build/test/` (git-ignored); the build steps in `docs/plans/run-plan.md` section 7 and `docs/HANDOFF.md`. Until the build script notarises the Plus copy itself, it is re-signed with a secure timestamp and sent to Apple by hand (issue #563).
**Refines:** [D-333](333-every-build-also-makes-a-private-meedyamuxer-plus-copy-that-is-never-published.md).
**Supersedes:** none.
