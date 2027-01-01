# Handoff (current state only; overwritten, not appended)

Updated 1 January 2027.

## Now
- Version 0.38.0, **internal test build 117** (from `9dc6b7ff`): made, Developer ID signed, notarised, stapled, accepted by Gatekeeper. Not published. Not yet tried.
- All work is on branch `wip`. Main AI tool: Claude Code. Next build number: 118.
- Normal and Plus apps are in the main checkout's `build/test/` (older ones in its `build<N>/` folders). The private Plus FFmpeg folder is `build/tool-builds/plus-ffmpeg-full`.
- Try build 117: put a failed job back (D-632), compare the free space figures (D-633), the "clear space before a job starts" setting (D-634), a mixed frame rate join, a surround downmix (on a receiver if possible).
- Newest published build: 88 (0.36.1, pre-release on `alpha`).
- Full test suite at `336458a0` (the code in build 117): 6,075 tests, 2 failures, 1 error, 5 skipped. All three were out-of-date tests; fixed in the commit that carries this page, and their three files pass (20 tests). The full suite has not been run again since.
- Build 117's DMG and `.sha256` are in `.claude/worktrees/b117-build/build/release/`.

- Joining mixed frame rates (#791, #207, D-629) is built and pushed, after build 115. Opus review round 1 found five serious faults and round 2 two more, caused by those fixes (the 16:9 choice refused ordinary files; long films refused because Apple's decoder ran out of time). All fixed; round 3, the last allowed, passed except that the 16:9 choice (engine only, no button yet) still refuses MPEG-2 MKVs made by MKVToolNix: #798. Speed-up of that check: #797. Smaller points: #796. Full suite at `1ff74607`: 6,008 tests, 1 failure (a working folder not on the clean-up list, fixed in `ae5faac2`). No Codex review, no real files or players. The "this video is really 16:9 / 4:3" choice is in the engine only (`declaredShape` job field); the app has no control for it.
- Known not to join: Apple hardware HEVC first and x265 with B-frames second, at one frame rate, into MP4 or MOV (#791).
- Downmixes carry Dolby Surround / Pro Logic by default (D-630, D-631): built and pushed (#793), Opus-reviewed once with no serious findings; the small fixes made after that review are **not reviewed**, and the Codex review has not been run. Full suite at `ae5faac2` (includes the #791 fixes): 6,023 tests, 0 failures, 5 skipped. Not run on the later small fixes (`c6dad819`; their affected modules passed). No listening test, not seen on screen. Plan: `docs/plans/downmix-surround.md`. Related: #794, #795, #799, #800, #801.

- New in build 117: failed jobs have their own section (D-632, #802); space checks count what macOS can clear (D-633, #803); an off-by-default "clear space before a job starts" setting (D-634, #804). Opus-reviewed, re-check found nothing serious; smaller points #805. Not seen on screen, never run by the app on a really full drive.
- **Build 119 work (pushed to `wip`, not reviewed, not in a build):** joins need far less room and time (no needless copies; clips with one setup go to MKVToolNix as they are, with the earlier way behind it), rechecks during a join are no longer rounded (D-637, D-638), and MP4/MOV remuxes and other large jobs show one rounded figure (D-639). #806, #808. Then for build 120: a sound-only failure goes straight to FFmpeg (D-640), and the three faults the Opus review found in the 119 changes are fixed (D-641); neither is reviewed. Wants an Opus review. Still open on #808: HDR and spliced over-ask, disc saves may under-ask, disc and TV joins are not sized before copying.

## Not checked (nobody has done these)
- Playing on Plex, Jellyfin, a television, QuickTime or Apple TV; a real network drive; a real disc; real HDR10+ or Dolby Vision films.
- The app's windows by a person; VoiceOver; a Mac without Homebrew or developer tools.
- A review by a different AI tool (rule A6), for anything since build 88. Decisions D-583 to D-615 are marked "not yet reviewed" in their commits; some had Opus review rounds.
- The full list is #769.

## Next
1. Sidecar file names (D-616) and saving all sing-along files (D-617, #768): built and pushed; review faults fixed (D-619, D-620), then D-621 (the owner: never touch existing pictures without a lookup), which had a focused review with nothing serious. Not tried in Plex, Jellyfin, Emby, Kodi or Infuse (#778). Smaller items: #776, #777, #781, #782. Possible faults still to check: #783 to #786.
2. Act on what trying build 117 shows. Open from this work: #794, #795, #796, #797, #798, #799, #800, #801.
3. Codex review, starting with joins and uncompressed sound (D-560 to D-592), then the file layout and repair (D-594 to D-610).
4. EIDR (D-623 to D-628, #788) and the `.nfo` switch (D-622, #787): built and pushed. The old-title setting (D-627, D-628) is not yet reviewed; this is the last review round allowed for EIDR. Not seen on screen, not in build 115. The shared tag names are on a branch in MeedyaSuite-specs, not merged.
5. #765: the workflow that copies updates from `main` to the other branches does not start.
6. Publish only when the owner asks for that build.

## Waiting on the owner
- GitHub's private reporting, secret scanning, push protection and branch protection are all off (#773). `SECURITY.md` has no private route that works: the organisation profile shows no email address. (The owner decided on 30 December to keep the repository public.)
- Which licence the project has (#774).
- Button questions (#770), the stray file and old branches (#771), the shared rules folder (#772).
- Try build 117.
- The shared side-file standard: seven questions in MeedyaSuite-specs pull request 20, then merging it. Muxer differs from the agreed safe file writing standard until they are answered. HDR burn-in rules are specs issue 19.

## Where things are
- Decisions: `docs/decisions/README.md` (search before asking). Plan: `docs/PROJECT_PLAN.md`. Building and its traps: `docs/BUILDING.md`. File map: `docs/LAYOUT.md`. Changes: `CHANGELOG.md`. Project rules: `.claude/CLAUDE.md`. Open work: GitHub issues. Sing-along burn-in design and related checks: MeedyaConverter #580 to #596.
- Standards that apply: B1, B2, B4, B5, B6, B9, B11, B12, B14. Not: B3, B7, B8, B10, B13. No scheduled check has a recorded date.
