# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 14 December 2026 (build 86 integrated, not yet notarised).

## Build 86 (v0.35.0 build 86): integrated on `b86-int`, tested, NOT notarised, NOT published

- Branch `b86-int` (pushed). Version bumped in `BuildApp.command` (0.35.0, build 86). Full suite 311 modules, 0 failed (before the last small review fix and the version bump; those were checked with their own modules and the Swift typecheck, 0 errors). One Opus review of the whole diff: one serious finding (a queued look-up held for review was not listed under Needs review), fixed in `b86-fix`; smaller points in #579.
- Contents: IAMF with chapters follow-ups (D-398); safer republish (D-399); saved-queue hardening (D-400); queued Look Up & Tag for several files (D-401, #503); per-language IAMF tracks measured only, not built (D-402, #561: a second IAMF track CAN be added by our own MP4 code, owner decides whether to build it); analysis cache key samples the middle of big files, make_test_build.zsh fixes, switch for reading .meedyameta files (D-407); core crate fixes pushed to MeedyaSuite-core `feature/work-in-progress` commits 355e53c and 2791c9e (D-408; bytes after the compressed data wait for the owner, #577); Credits and Licences screen (D-409, follow-up #578); #526 and #557 points 3 and 5.
- Build 85 (v0.34.0) is still not published; its notarised test pair in `build/test/` was built from `ad75c6d` and lacks the later commits. Build 86 includes everything in build 85.
- Not verified: every new screen by hand, queued look-up against live catalogs, queue restore after a real quit, FDK path, IAMF playback on a device.

## Waiting on the owner

- Re-store the notary login (`xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <Apple ID> --team-id Y5XK559SV9`, run by the owner); then the notarised test pair for build 86 (needs a clean worktree, `build/release/` empty, `MEEDYA_ANALYSIS_HELPER_BUILD` set) goes in `build/test/`.
- GitHub trial must be on the MeedyaSuite organisation for code scanning; merge PRs #572 to #575 (security configuration).
- Decisions: #577 (bytes after compressed data), whether to build per-language IAMF tracks (#561, D-402).
- Real disc subtitle files for the OCR check; karaoke results (#488); whether old `build/test-build84*` folders can go.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
