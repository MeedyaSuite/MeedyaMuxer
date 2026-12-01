# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** #130 (D-058; `9c8e142`, `77fb976`, `83de636`, `443b56f`): an MKV made from an MKV is compared element by element with its source; chapters, tags, attachments, links and track details are written back, and what cannot be kept is named and asked about. It also fixes #99, #102 and part of #101. Result table: comment on #130. Before it: #125 (`040dbf3`) and #81 (`a565a33`). Nothing since P02 is reviewed; earlier container fault fixes (`93cca7d` to `953f0b7`) are in the same branch, check their review state on their issues. #114 and #104 (`db0ad62`) are not reviewed.
- **Open:** from #130: #132 (header compression and rare Matroska elements cannot be kept), #133 (rebuild the FDK FFmpeg with zlib), #134 (joins are not compared). From P04b: #115, #116, #117, #118, #122, #123. #43 (MP4 and MOV clips with chapters are refused as join inputs). From #81: #126, #127, #128. #124 (movie-level tag lists are not written to MKV).
- **Checks:** 358 tests (3 expected failures that record missed targets) passed after #130.
- **Next:** the Opus review R2 findings for MP4 and MOV joins are being planned (package P04c, `3ae022d`); #130 needs an independent review. MKVToolNix is to be included in the app (D-059, #131).
- **Local app:** `build/MeedyaMuxer.app` in the work worktree was rebuilt from the #130 code (normal build, reusing the earlier FDK encoder). The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, QuickTime Player, real recordings, real Keychain prompts.
- **Waiting on the owner:** merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035); whether queued MKV remuxes may still reorder sound and subtitle tracks (#130, they now keep every default flag).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
