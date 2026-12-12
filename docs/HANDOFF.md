# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 12 December 2026 (build 84 ready, not published).

## Build 84 (v0.33.0 build 84): finished and checked; owner is testing the local copy, publish NOT approved

Everything is on branch `wip` (commit after `cf3968c`; version 84 / 0.33.0). On 12 December the owner answered "Not yet, I want to test the local copy first": nothing is merged to `alpha`, notarised or published. Test copies (git-ignored, not notarised, signed with the Developer ID without Apple's timestamp): `build/test-build84/MeedyaMuxer.app` (standard local build) and `build/test-build84/MeedyaMuxer Plus.app` (private Plus copy with FDK AAC, D-333, never published). The older Plus copy in `build/release/MeedyaMuxerPlus/` is untouched. The app in `/Applications/MeedyaSuite` was not touched.

Contents: D-341 list (Time Machine pause #537; AAC copy start #522; joins with a chapterless clip #529 with a guard so a clip's own chapters are never dropped; Dolby settings in joins #515/#516; sound labels; queue safety and queue changes during a run; IAMF inside the MP4 movie; Suggest Chapters simple view, Fewer/Normal/More, pictures for new chapters, shortest first/last chapter; delete closes the gap; cosmetic-only loss box skipped; rename a chapter from the list; full guide audit) plus owner-added items: HDR/Dolby Vision options judged from the main video track and HDR10+ detection fix (P17), MKV attachments that MP4 cannot hold are a listed detail instead of a refusal (P18, #543, D-364), Dolby Vision add scope setting "Add Dolby Vision to" main video only / every video track (P19, D-362), single-pass reading for multi-track Dolby Vision (P20, D-363). Decisions D-338 to D-365.

Testing: full suite about 290 modules; only environment failures remain (`test_mkvtoolnix_bundle` hangs on `c++filt` via Python here; `test_analysis_speed` Stop test fails identically on build 83, #532). Swift typecheck 0 errors. Opus reviews: whole diff, two fix rounds, and P17 to P20 (no serious problems). Smaller findings: #542, #546. NOT done: nobody has clicked any new screen in the real app; the owner's manual check list is at the end of [plans/build84-plan.md](plans/build84-plan.md) and [plans/build83-suggest-chapters.md](plans/build83-suggest-chapters.md), plus: queue the Prince of Egypt film to MP4 (attachment now listed), check the Dolby Vision options on it, rename a chapter by double-click.

Next: when the owner approves, PR `wip` to `alpha`, release procedure in [plans/run-plan.md](plans/run-plan.md) section 7 (notarise, verify from the mounted DMG, publish the pre-release). Build 85 candidates: #542, #546, #539 (analysis in .meedyameta), #540, #544 follow-ups, #545, saving the queue across a quit, OCR step 4.

## Previously: build 83 (v0.32.0) published 11 December 2026

DMG SHA-256 `9cb25f5fb1cda3059a3580d074ecf4fe14b5ae1797b8cd8d3799a989d5cb802a` (pre-release `v0.32.0-build83-alpha`). Local `build/release/` still holds build 83 and the private Plus copy until build 84 replaces them.

## Waiting on the owner

Build 84 publish approval; real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). The 4K join of 10 December is not frame-exact (#520) and has no catalog tags (#521): keep its sources until re-joined.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
