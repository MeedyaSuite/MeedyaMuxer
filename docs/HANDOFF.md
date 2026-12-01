# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** P04b (`10aa85c`, D-054): aligned sound edits in MP4 and MOV joins, packet counts at cuts, SEI removal. 323 tests (4 of them expected failures that record missed targets) and a normal build passed. Nothing since P02 is reviewed; earlier container fault fixes (`93cca7d` to `953f0b7`) are in the same branch, check their review state on their issues. #114 and #104 (`db0ad62`) are not reviewed or need their own review.
- **Do not release yet:** a join of two or more sections with sound other than AAC (AC-3 included) into MP4 or MOV is refused until #121 is decided (the design's rule for measuring it is wrong). Also open from P04b: #122 (three figures miss targets, all within 1 ms), #123 (late first section), #116, #117, #118.
- **Next:** a design answer for #121 (Opus), then P05; the Opus review R2 covers P02 to P05 with P04b.
- **Local app:** `build/MeedyaMuxer.app` in the work worktree was rebuilt after P04b and is signed with the Developer ID certificate. The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, real recordings, real Keychain prompts.
- **Waiting on the owner:** merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
