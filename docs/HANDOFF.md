# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 14 December 2026 (build 86 integrated, tested and notarised as an internal test pair).

## Build 86 (v0.35.0 build 86): integrated on `b86-int`, tested, notarised test pair built, NOT published

- Branch `b86-int` (pushed). Version bumped in `BuildApp.command` (0.35.0, build 86). Full suite 312 modules, 0 failed on the merged tree (commit 59c8288), Swift typecheck 0 errors. Two Opus reviews: the first found one serious problem (a queued look-up held for review was not listed under Needs review), fixed; the second (last changes) found none. Smaller points: #579, #581.
- Contents: IAMF with chapters follow-ups (D-398); safer republish (D-399); saved-queue hardening (D-400); queued Look Up & Tag for several files (D-401, #503); per-language IAMF tracks measured only, not built (D-402, #561: a second IAMF track CAN be added by our own MP4 code, owner decides whether to build it); analysis cache key samples the middle of big files, make_test_build.zsh fixes, switch for reading .meedyameta files (D-407); core crate fixes pushed to MeedyaSuite-core `feature/work-in-progress` commits 355e53c and 2791c9e (D-408), and refusing bytes after the compressed data (D-414, core commit 3096d07; the shipped helper needs a rebuild to pick it up); Credits and Licences screen (D-409, follow-up #578); #526 and #557 points 3 and 5; the technical error trace is shown in the Run Log again (D-416); an old picture of a different file type goes to the Trash (D-417, replaces D-380 in part); per-language IAMF tracks are planned for build 87 (D-415, #580).
- Notarised internal test pair (D-383, built from `b86-int` 5bcc5a2 on 14 December, helper from MeedyaSuite-core 3096d07): `build/test/MeedyaMuxer.app` and `build/test/MeedyaMuxerPlus.app`, both 0.35.0 build 86, Apple status Accepted, stapled, Gatekeeper accepted; neither app was launched by hand. They replaced the build 85 pair. The build 84 release outputs were moved (not deleted) to `build/previous/previous-0.33.0-84/`.
- Build 85 (v0.34.0) is not published; build 86 includes everything in it, so the next release is build 86.
- Not verified: every new screen by hand, queued look-up against live catalogs, queue restore after a real quit, FDK path, IAMF playback on a device.

## Waiting on the owner

- Try the build 86 test pair; then say whether to release it (PR `wip` into `alpha`, release build, publish: procedure in `plans/run-plan.md` section 7; needs the owner's approval each step).
- GitHub trial must be on the MeedyaSuite organisation for code scanning; merge PRs #572 to #575 (security configuration).
- Nothing open on decisions. Next free decision number: D-418 (D-410 is held for the own-FFmpeg work, P10, not built).
- Real disc subtitle files for the OCR check; karaoke results (#488); whether old `build/test-build84*` folders can go.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
