# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 11 December 2026 (build 83 in progress).

## Build 83 (Suggest Chapters, #294; Credits, #531): in progress, not yet reviewed

Plan: [docs/plans/build83-suggest-chapters.md](plans/build83-suggest-chapters.md) (decisions D-264 to D-272, D-338, D-339).
Branches: `b83` (code, HEAD `a6a6844`, packages P1 to P3 committed, each marked not yet reviewed) and `b83-docs`
(documentation: the guide section, the Credits note and this file). Nothing is merged, tagged or published.

Done: worker commands, the sheet, the four ways in, the Settings group, the Credits "Bundled tools" section and the FDK
line (shown only when the encoder file is really in the app), the guide's "Suggesting chapters" section (docs only).
Guide tests (`test_user_guide`, `test_guide_text_181`, `test_broadcast_guide`) pass with a scratch HOME and TMPDIR: 31 tests.
The decisions check passes.

Waiting:

- Opus review of P1 to P3 and of the documentation (not started).
- Full suite (`python3 -m unittest discover -s tests -q`) on `b83` (not run for build 83 yet).
- Build under D-338 (build, notarise, DMG; publishing a pre-release is allowed only once all tests and reviews pass).
- Owner's manual click-through of the new screens. Nobody has clicked them. The checklist is not yet in the plan (the plan
  on `b83` has no section 4 to list it).
- D-340 (the rule that an existing chapter end running past a new chapter moves to that chapter's start) is in the code
  (commit `28a61f1`) and in the guide, but there is no `docs/decisions/340-*` file and no entry in the register yet.

## Build 84: planned, approval NOT yet given

Planner's list, in suggested order: #522, #529, #515 and #516, #498, #499 and #508, #506 and #509, #503 and #506, and IAMF
as an extra track inside the movie. Build 84 starts only after build 83 is built and its tests and reviews pass, and
only when the owner approves it (D-338 does not give that approval).

## Later

Real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). Older follow-ups: #501, #502, #505,
#507, #514, #523.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
