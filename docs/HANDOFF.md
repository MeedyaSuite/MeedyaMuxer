# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** P02 test support (`be1a06a`) and P03 joins with AAC sound or HEVC, step 2a-i (`f8655ca`, #45). 275 tests and a normal build pass. Neither is reviewed. Earlier container fault fixes (`93cca7d` to `953f0b7`) are in the same branch; check their review state on their issues.
- **#104 built (not reviewed):** copies keep a recording's named camera tags in `moov/meta`, where Apple software reads them; 283 tests pass. Follow-ups filed as issues.
- **Do not release yet:** MP4 and MOV joins now export but the sound drifts at each join point until P04 (4.10.5) is built.
- **Next:** P04, then P05; the Opus review R2 covers P02 to P05.
- **Found while building, not in the design:** #106 (non-AAC cuts), #107 (AAC start-up longer than one packet loses about 23 ms at the start of a first cut section), #108 (whole MKV AAC clips fail to export to MP4, as before).
- **Local app:** `build/MeedyaMuxer.app` in the work worktree holds P03 and is signed ad hoc (built without access to the Developer ID certificate), so Keychain permission will not carry over. Rebuild normally before the owner tries it. The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, real recordings, real Keychain prompts.
- **Waiting on the owner:** merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
