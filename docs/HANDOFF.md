# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** #104 (`db0ad62`, camera tags stay where Apple reads them) and P04, **partly built** (#45): MP4 and MOV joins get one edit per section. 289 tests and a normal build passed then; after #114, 291 tests and a normal build pass. Nothing since P02 is reviewed; earlier container fault fixes (`93cca7d` to `953f0b7`) are in the same branch, check their review state on their issues.
- **Since then:** #114 (trim player left FFmpeg running) fixed, with the uncancelled clip reading from #64; `tests/test_trim_player.py`. Not reviewed. A copy of the app built before this fix keeps those processes until it is quit.
- **Do not release yet:** whole H.264 + AAC joins into MP4 and MOV are now in step in AVFoundation, but HEVC (the fixtures) and joins of several trimmed sections are refused with "choose MKV" until #111 is designed. Also open: #112, #113.
- **Next:** a design session for #111 to #113 (Opus), then P05; the Opus review R2 covers P02 to P05. #104 needs its own review.
- **Found while building:** #106, #107 (now logged, not fixed), #108, #109, #110.
- **Local app:** `build/MeedyaMuxer.app` in the work worktree holds both changes and is signed with the Developer ID certificate. The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, real recordings, real Keychain prompts.
- **Waiting on the owner:** merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
