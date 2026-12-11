# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 11 December 2026 (build 83 published).

## Build 83 (v0.32.0 build 83): published, 11 December 2026

Pre-release `v0.32.0-build83-alpha` on GitHub (source commit `72b5a6b` on `alpha`, PR #535). Suggest Chapters screen (#294, D-338, D-340) and the Credits "Bundled tools" section plus FDK line (#531, D-339). Full suite 276 modules, 0 failed; three Opus review rounds, the last clean. DMG notarised, stapled and checked from the mounted image (signature, Gatekeeper, version, no FDK file, `--setup-tools`, join smoke test). DMG SHA-256 `9cb25f5fb1cda3059a3580d074ecf4fe14b5ae1797b8cd8d3799a989d5cb802a`; the downloaded copy matched. Local: `build/release/` (build 83 only) and the private Plus copy in `build/release/MeedyaMuxerPlus/` (D-333, never published). Nobody has clicked the new screen: the owner's manual check list is at the end of [plans/build83-suggest-chapters.md](plans/build83-suggest-chapters.md).

## Next: build 84 (approval NOT yet given)

The planner's list: #522, #529, #515/#516, #498/#499/#508, #506/#509, #503/#506, IAMF sound inside the movie (D-309
point 2). Left out: saving the queue across a quit, OCR step 4. Follow-ups from build 83: #532 (flaky test), #533 and
#534 (smaller Suggest Chapters findings; #534 is a too-short chapter when the gap is set below one picture).

## Waiting on the owner

Real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). Told, no action required: the 4K join
of 10 December is not frame-exact (#520) and has no catalog tags (#521), so keep its sources until re-joined.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
