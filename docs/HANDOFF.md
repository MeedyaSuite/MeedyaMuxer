# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** P05 (subtitles and chapters re-timed in MP4 and MOV joins, partly met), after #119 (`9d53a4c`, no tag written twice) and #121 (`bd9559c`, AC-3 drift at join points, D-055). Nothing since P02 is reviewed; earlier container fault fixes (`93cca7d` to `953f0b7`) are in the same branch, check their review state on their issues. #114 and #104 (`db0ad62`) are not reviewed.
- **Open:** P05's acceptance needs #81 (move it forward from P38) and #125. From P04b: #115 (other sound at join points is still refused), #116, #117, #118, #122, #123. New: #124 (movie-level tag lists are not written to MKV).
- **Checks:** 334 tests (3 expected failures that record missed targets) passed after P05.
- **Next:** decide where #81 and #125 go (Opus); the Opus review R2, which covers P02 to P05 with P04b, #119 and #121.
- **Local app:** `build/MeedyaMuxer.app` in the work worktree was rebuilt after P05 (normal build) and is signed with the Developer ID certificate. The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, real recordings, real Keychain prompts.
- **Waiting on the owner:** merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
