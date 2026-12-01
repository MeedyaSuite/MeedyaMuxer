# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** #125 (`040dbf3`, a cut's chapters stay on its pictures) and #81 (`a565a33`, MP4 and MOV chapter gaps closed and reported, D-056), which meet P05's acceptance on generated clips. Nothing since P02 is reviewed; earlier container fault fixes (`93cca7d` to `953f0b7`) are in the same branch, check their review state on their issues. #114 and #104 (`db0ad62`) are not reviewed.
- **Open:** from P04b: #115 (other sound at join points is still refused), #116, #117, #118, #122, #123. #43 (MP4 and MOV clips with chapters are refused as join inputs). From #81: #126 (a chapter running past the next stops the job), #127 (late first chapter in a remux), #128 (audio outputs and plain copies). #124 (movie-level tag lists are not written to MKV).
- **Checks:** 341 tests (3 expected failures that record missed targets) passed after #81.
- **Next:** the Opus review R2, which covers P02 to P05 with P04b, #119, #121, #125 and #81.
- **Local app:** `build/MeedyaMuxer.app` in the work worktree was rebuilt from `a565a33` (normal build). The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, QuickTime Player, real recordings, real Keychain prompts.
- **Waiting on the owner:** merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
