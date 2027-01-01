# Handoff (current state only; overwritten, not appended)

Updated 1 January 2027.

## Now
- Version 0.38.0, **internal test build 116** (from `b942c4ed`): made, Developer ID signed, notarised, stapled, accepted by Gatekeeper. Not published. Not yet tried.
- All work is on branch `wip`. Main AI tool: Claude Code. Next build number: 117.
- Normal and Plus apps are in the main checkout's `build/test/` (115 moved to `build/test/build115/`). The private Plus FFmpeg folder is now `build/tool-builds/plus-ffmpeg-full` (the copy in the temporary area lost its licence files to the system clean-up).
- Try build 116: a mixed frame rate join, and a join with a surround downmix (listen on a receiver if possible).
- Newest published build: 88 (0.36.1, pre-release on `alpha`).
- Full test suite at commit `81a7ff6c` (all naming, sing-along and wording changes): 5,927 tests, 1 failure, 5 skipped. The failure was a random one: the decoding-message count for a damaged file depended on thread timing. Fixed in the commit that carries this page; the analysis tests pass (the once-failing one 20 times in a row). The full suite has not been run again since that fix or the damaged-checksum-list fix (`fe8ad8d0`).
- Build 116's DMG and `.sha256` are in `.claude/worktrees/b116-build/build/release/`.

- Joining mixed frame rates (#791, #207, D-629) is built and pushed, after build 115. Opus review round 1 found five serious faults and round 2 two more, caused by those fixes (the 16:9 choice refused ordinary files; long films refused because Apple's decoder ran out of time). All fixed; round 3, the last allowed, passed except that the 16:9 choice (engine only, no button yet) still refuses MPEG-2 MKVs made by MKVToolNix: #798. Speed-up of that check: #797. Smaller points: #796. Full suite at `1ff74607`: 6,008 tests, 1 failure (a working folder not on the clean-up list, fixed in `ae5faac2`). No Codex review, no real files or players. The "this video is really 16:9 / 4:3" choice is in the engine only (`declaredShape` job field); the app has no control for it.
- Known not to join: Apple hardware HEVC first and x265 with B-frames second, at one frame rate, into MP4 or MOV (#791).
- Downmixes carry Dolby Surround / Pro Logic by default (D-630, D-631): built and pushed (#793), Opus-reviewed once with no serious findings; the small fixes made after that review are **not reviewed**, and the Codex review has not been run. Full suite at `ae5faac2` (includes the #791 fixes): 6,023 tests, 0 failures, 5 skipped. Not run on the later small fixes (`c6dad819`; their affected modules passed). No listening test, not seen on screen. Plan: `docs/plans/downmix-surround.md`. Related: #794, #795, #799, #800, #801.

- After build 116, not in any build: failed jobs have their own section (D-632, #802), and space checks count what macOS can clear (D-633, #803; **not reviewed**, never tried on a full drive; the optional disk-image test was not written). Full suite not run on either. Also the off-by-default "clear space before a job starts" setting (D-634, #804; **not reviewed**, the built step never run on a really full drive). Next: Opus review of D-633 and D-634, then build 117.

## Not checked (nobody has done these)
- Playing on Plex, Jellyfin, a television, QuickTime or Apple TV; a real network drive; a real disc; real HDR10+ or Dolby Vision films.
- The app's windows by a person; VoiceOver; a Mac without Homebrew or developer tools.
- A review by a different AI tool (rule A6), for anything since build 88. Decisions D-583 to D-615 are marked "not yet reviewed" in their commits; some had Opus review rounds.
- The full list is #769.

## Next
1. Sidecar file names (D-616) and saving all sing-along files (D-617, #768): built and pushed; review faults fixed (D-619, D-620), then D-621 (the owner: never touch existing pictures without a lookup), which had a focused review with nothing serious. Not tried in Plex, Jellyfin, Emby, Kodi or Infuse (#778). Smaller items: #776, #777, #781, #782. Possible faults still to check: #783 to #786.
2. Act on what trying build 116 shows. Open from this work: #794, #795, #796, #797, #798, #799, #800, #801.
3. Codex review, starting with joins and uncompressed sound (D-560 to D-592), then the file layout and repair (D-594 to D-610).
4. EIDR (D-623 to D-628, #788) and the `.nfo` switch (D-622, #787): built and pushed. The old-title setting (D-627, D-628) is not yet reviewed; this is the last review round allowed for EIDR. Not seen on screen, not in build 115. The shared tag names are on a branch in MeedyaSuite-specs, not merged.
5. #765: the workflow that copies updates from `main` to the other branches does not start.
6. Publish only when the owner asks for that build.

## Waiting on the owner
- GitHub's private reporting, secret scanning, push protection and branch protection are all off (#773). `SECURITY.md` has no private route that works: the organisation profile shows no email address. (The owner decided on 30 December to keep the repository public.)
- Which licence the project has (#774).
- Button questions (#770), the stray file and old branches (#771), the shared rules folder (#772).
- Try build 116.
- The shared side-file standard: seven questions in MeedyaSuite-specs pull request 20, then merging it. Muxer differs from the agreed safe file writing standard until they are answered. HDR burn-in rules are specs issue 19.

## Where things are
- Decisions: `docs/decisions/README.md` (search before asking). Plan: `docs/PROJECT_PLAN.md`. Building and its traps: `docs/BUILDING.md`. File map: `docs/LAYOUT.md`. Changes: `CHANGELOG.md`. Project rules: `.claude/CLAUDE.md`. Open work: GitHub issues. Sing-along burn-in design and related checks: MeedyaConverter #580 to #596.
- Standards that apply: B1, B2, B4, B5, B6, B9, B11, B12, B14. Not: B3, B7, B8, B10, B13. No scheduled check has a recorded date.
