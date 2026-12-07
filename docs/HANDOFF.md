# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 6 December 2026 on branch
`feature/properties-view`. The build, release and other-branch state is in `docs/HANDOFF.md` on `main` (`git show
origin/main:docs/HANDOFF.md`); this file replaces it only on this branch, so expect a merge to keep both.

- **Branch:** `feature/properties-view` (from `main` at `a6f2cfd`), pushed, **not yet reviewed**, no PR. Worktree
  `../MacRemuxHelper-properties`.
- **What it is:** the grouped Properties view (#349, D-190 to D-195, plan [plans/properties-view.md](plans/properties-view.md),
  JSON format [properties-json.md](properties-json.md)). Commits: plan `53e0f2c`; P1 merge rules `49b778c`; P2 worker
  command `9458be7`; P3 structured scan facts `e878273`; P4 Swift model `931a3cc`; P5 the view `cd8947f`; P6 documents
  (next commit).
- **Tested:** generated media with stored FFprobe and MediaInfo output (3 files), hostile and fuzzed input, fake hanging,
  flooding and failing tools, window-less layout and model checks, `swiftc -typecheck` on the whole BuildApp list. The
  app was never launched; VoiceOver and the save window were not tried.
- **Next:** Opus review of P1, P2 with P3, and P5 (P4 with P5, P6 read with P5). Then the click-through in #359. Later
  packages: #352 to #358 (L1 to L7); #360 holds what was left out (peak bit rate over stated maximum, View-menu entries).
- **No CI:** the repository has no continuous-integration job, so the decisions shape check (`check_decisions_recorded.py` from the decisions starter) runs only by hand.
- **Review fixes:** the Opus review of 854a8d5 was fixed in the commits after it (D-196); the smaller findings are one tracker issue linked to #349.
- **Long lines (D-197):** the text views wrap with a hanging indent by default; a Settings choice and a toolbar choice switch to sideways scrolling. Measured in a window that was never shown; not seen in the running app.
- **Waits on the owner:** review, PR and merge (not done by the builder); no release is built from this branch.
