# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 7 December 2026.

- **Branch `release/build-72`** (from `origin/main` at `a6f2cfd`), pushed, **not yet reviewed**, no PR, no tag. It holds
  ten feature and fix branches joined by ordinary merge commits, in this order: `feature/remux-trim` (Trim in Remux,
  D-154 to D-158), `fix/ffmpeg-91` (FFmpeg 9.0.x and 9.1, D-200, D-201), `fix/dmg-window-text` (D-170),
  `feature/release-channels`, `fix/settings-layout` (D-180), `fix/main-window-layout` (D-185),
  `fix/properties-characters`, `feature/properties-view` (D-190 to D-197), `feature/metadata-lookups` (D-210 to D-218)
  and `feature/language-box-source-tag` (D-220, D-221). Each branch's own handoff text was dropped in the merge; the
  branches themselves and the tracker keep their detail.
- **Integration fixes on this branch:** conflict resolutions in `BuildApp.command` (both file lists kept),
  `src/MacRemuxHelperApp.swift`, `src/remux_helper.py`, `docs/USER_GUIDE.md`, `docs/decisions/README.md` and
  `tests/test_resizable_sheets.py` (three popovers now); FFmpeg version reporting catches every exception so it can
  never stop a job (`src/ffmpeg_choice.py`, `report_ffmpeg_choice`).
- **Decisions check:** `tools/audit-checks/check_decisions_recorded.py` now passes (the D-170 wording was fixed).
- **Full suite on this branch:** ran, 2089 tests; the 2 failures were `join_speed` aud (#364) and a `picture_bars` label
  test, and the `picture_bars` test is now fixed. #364 is the one known failure left.
- **Not yet done:** an Opus review of the merged result. Build 72 (v0.24.0) is being built from this branch, not
  published (version set in `a2a1a2d`).
- **Waits on the owner:** the click-throughs and deletions listed in the tracker (#299, #302, #303, #295, #253, #275,
  #286, #196, #283); whether FFmpeg should later be bundled; any PR, merge, tag or release.
- **Settled, not open:** every decision in [decisions/README.md](decisions/README.md); search it before asking the owner.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is the
  release procedure), [decisions/README.md](decisions/README.md), [USER_GUIDE.md](USER_GUIDE.md).
