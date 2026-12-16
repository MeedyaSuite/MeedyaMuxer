# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 16 December 2026.

## Where the work is

Build 88 (0.36.1) is published as an alpha pre-release from `alpha` at `a4482ac` (D-439, D-435). Build numbers count up (A18); the next is 89.

Branch `b89` holds build 89 (D-440): (1) the folder split of `src/` into `src/apple/` and `src/engine/` (commit `0dbe4ff`, no behaviour change; map in `docs/LAYOUT.md`); (2) the Live Activity for macOS 27.3 and later (D-441): add-on `Contents/PlugIns/MeedyaMuxerLiveActivity.appex`, files `src/apple/LiveActivity*.swift`, Settings switch "Show progress in the menu bar (Live Activity)" (off by default), checks in `tests/test_live_activity.py` and `tests/live_activity_state_check.swift`. The version in `BuildApp.command` (`app_build`, `app_version`) is still 88 / 0.36.1 and must be set to 89 at release time. Branch `b89` is pushed; not merged, no PR, no tag. Not yet reviewed (Opus review and the full test suite still to run).

## What was checked, and not

Checked for the Live Activity: the rules by a Swift check program; the app and the add-on compile against the macOS 27.3 SDK (the installed Xcode); ActivityKit is weakly linked in the app (`otool -L`); the add-on signs ad hoc with its sandbox file; targeted tests (live activity, guide coverage, user guide, DMG, notarisation, comment coverage).
Not checked: anything that needs macOS 27.3 on a real Mac (this Mac runs 27.2.1): whether the card appears, Developer ID and unsandboxed-app behaviour, update limits, looks, the eight-hour cut-off, the add-on's entry point loading; a real launch on macOS 13; a signed and notarised build with the add-on inside; the full 60-minute suite on b89.

## Waiting on the owner

- A Mac on macOS 27.3 to try the Live Activity; the switch stays off by default until then (D-441).
- Try the build 87 test pair in `build/test/` (earlier report on the screens still open).
- Decisions: GitHub setting "Allow Actions to create and approve pull requests" or a GitHub App for MeedyaSuite-tools and FFmpeg-complete; approve creating private repo `MeedyaSuite/MeedyaSuite-tools-private`; any move beyond alpha.

## Next

Opus review of `b89`, the full suite, then (with owner approval) the build 89 release steps as in D-435. Minor follow-ups are issues: #590 (FFmpeg choice minor points), #583 (wire `tools/fetch_tools.zsh` once real pins exist), #582, #580. Next free decision number: D-442.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
