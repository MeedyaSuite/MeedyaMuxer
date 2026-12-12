# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 12 December 2026 (build 84 ready, not published).

## Build 84 (v0.33.0 build 84): built and tested, publish approval NOT yet given

Everything is on branch `wip` (version set to 84 / 0.33.0). Contents (D-341 and later): Time Machine pause (#537, D-342), AAC copy start fix (#522), joins with a chapterless clip (#529, plus a guard so a clip's own chapters are never dropped), Dolby settings kept in joins (#515/#516), sound labels (#498/#499/#508), queue safety and queue changes during a run (#503/#506/#509 part), IAMF sound inside the MP4 movie (#345, #502 parts), Suggest Chapters simple view with Fewer/Normal/More, pictures for new chapters, shortest first and last chapter (D-343..D-345), delete closes the gap (D-346), cosmetic-only loss box skipped (D-347, D-349), rename a chapter from the list, full help and guide audit, decisions D-350 to D-360 (applied from principles). Left out: saving the queue across a quit, OCR step 4.

Testing: full suite 287 modules; remaining failures are environment only: `test_mkvtoolnix_bundle` hangs here on `c++filt` via Python, `test_analysis_speed` Stop test fails the same way on build 83 (#532). Swift typecheck 0 errors. Three Opus reviews (whole diff, then fixes twice); smaller findings in #542. NOT done: nobody has clicked any new screen in the real app (manual list in [plans/build84-plan.md](plans/build84-plan.md) end section and [plans/build83-suggest-chapters.md](plans/build83-suggest-chapters.md)).

Next: ask the owner for approval to notarise and publish build 84; then PR `wip` to `alpha`, release procedure in [plans/run-plan.md](plans/run-plan.md) section 7. Owner decision still to confirm: S3 (when the app cannot tell whether a drive is the Time Machine drive it asks nothing, D-352).

## Previously: build 83 (v0.32.0) published 11 December 2026

DMG SHA-256 `9cb25f5fb1cda3059a3580d074ecf4fe14b5ae1797b8cd8d3799a989d5cb802a` (pre-release `v0.32.0-build83-alpha`). Local `build/release/` still holds build 83 and the private Plus copy until build 84 replaces them.

## Waiting on the owner

Build 84 publish approval; real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). The 4K join of 10 December is not frame-exact (#520) and has no catalog tags (#521): keep its sources until re-joined.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
