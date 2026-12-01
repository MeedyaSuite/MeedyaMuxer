# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** P04c, MP4 and MOV joins use the sound-led layout (D-060; `7ee8e85`, `6662e3d`, `35223f9` and the documentation commit after them; #45, #129, #108, #117, #121). Not reviewed. Differences from the design: exact-starts 4.12, "As built". Before it: #130 (D-058), reviewed at `e481e95`.
- **Since:** #130 fixes: MKV dates with fractions of a second (`75511b1`), stored track compression no longer counted as lost (`777a8e9`), and the best sound marked as default in MKV remuxes (D-061; the commit after it). Not reviewed. Then #142 (D-064): MP4 and MOV joins end a section's last picture early when its sound stops a few ms short, found by review R2b. Not reviewed. Whole PCM clips with short sound still stop at export (#118), as on `main`.
- **Open:** from P04c: #135, #137 to #140. From #130: #132, #133, #134, #141 (smaller review points). From earlier join work: #115, #116, #118, #122, #123. Also #43, #124, #126 to #128.
- **Checks:** 414 tests passed after P07. One test failed once in an earlier run and passes on repeat (#143).
- **Next:** P08 (lead-ins, #65, #138). P06 and P07 are built, not reviewed. Independent reviews of #142, P06, P07 (R3) and the #130 fixes. MKVToolNix is to be included in the app (D-059, #131).
- **Local app:** `build/MeedyaMuxer.app` in the work worktree was rebuilt from this branch after P07 (normal build). The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, QuickTime Player, real recordings, real Keychain prompts.
- **Waiting on the owner:** playing the two test joins in `build/owner-checks/` in QuickTime Player (#136); merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
