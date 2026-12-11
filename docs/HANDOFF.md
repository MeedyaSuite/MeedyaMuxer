# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 11 December 2026 (build 82 published).

## Build 82 (v0.31.0 build 82): published, 11 December 2026

Pre-release `v0.31.0-build82-alpha` on GitHub (source commit `18ca1c9` on `alpha`, from `wip` through PR #530). Approved by
D-337 after the full suite passed (275 modules, 0 failed). DMG notarised, stapled and checked from the mounted image
(signature, Gatekeeper, version, no FDK file, `--setup-tools`, join smoke test). DMG SHA-256
`5a06bf754663819c9fe8a63a524c60b3c35a56134823d6fb57a3f5e6de572d1b`; the downloaded copy matched. Contents: D-323 to
D-331, D-333 to D-336, #512, #513, #519, #520, #521, #525, #527. Local files: `build/release/` (build 82 only) and the
private Plus copy in `build/release/MeedyaMuxerPlus/` (D-333, never published). Nobody has clicked the new screens.
The IAMF copy test was not repeated on a real file (only the bundled decoder was started).

## Waiting on the owner

Real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). Told, no action required: the 4K join
of 10 December is not frame-exact (#520) and has no catalog tags (#521), so keep its sources until re-joined; the
internal disk had only 17 GB free.

## Later builds

IAMF as an extra track in the movie; adding jobs while a queue runs and saving the queue (#503, #506); OCR step 4;
#501, #502, #505, #507 to #509, #514 to #516, #522, #523 and older follow-ups.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
