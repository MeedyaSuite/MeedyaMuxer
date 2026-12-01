# Handoff

Current state at 1 December 2026. History is in Git and the issues.

- **Work branch:** `feature/audio-formats` (worktree `../MacRemuxHelper-apac`), pushed. Version unchanged: v0.19.6 build 64. It holds every open feature branch of the run. `main` is at `5327eff` and still has the APAC fault; pull request #61 (that refusal only) awaits the owner's merge.
- **Order of work:** [plans/run-plan.md](plans/run-plan.md). Designs: [exact starts](plans/exact-starts.md) and [metadata and formats](plans/metadata-and-formats.md). Decisions: [register](decisions/README.md).
- **Last landed:** automatic Auro-3D detection (A1; D-051, D-052, D-066; #38, #150): `8297180`; copied third-party method in `src/auro_detect.py`, swap for MediaInfo is #153. Not reviewed. Unverified on real Auro-3D material; ask the owner for their sample. Before it, the per-track manual choice (`285c832`), also not reviewed.
- **Before it:** P08 and P09, hidden lead-ins for MP4 and MOV (D-065; `7d0b167` and `0532a48`; #65, #138). Not reviewed. A section starts on the chosen frame for H.264 and HEVC **without B-frames**; with B-frames it starts at the keyframe, because Apple's reader stalled on HEVC lead-ins too (#147, waiting for the owner). Differences: exact-starts, "As built (P08)". Then `9aeac3f` (#145, wording and a test guard).
- **Earlier:** P04c, the sound-led layout (D-060; #45, #129), #142 (D-064), P06, P07, and the #130 fixes (D-058, D-061). An Opus review of commits up to `34e298b` reported no serious findings; its two small points are done (#145), and #146 records smaller faults.
- **Open:** from P08: #147, #148, #149. From P04c: #135, #137, #139, #140. From #130: #132, #133, #134, #141. From earlier join work: #115, #116, #118, #122, #123. Also #43, #124, #126 to #128, #143, #146.
- **Checks:** all tests passed on this Mac after Auro-3D detection. Apple's reader can stall a test that decodes a B-frame lead-in; those tests read with FFmpeg only.
- **Next:** independent review of P08 and P09 (R3) and of both Auro-3D changes. Then P10 onwards (re-compression in MKV). MKVToolNix is to be included in the app (D-059, #131).
- **Local app:** `build/MeedyaMuxer.app` in the work worktree was rebuilt from this branch after Auro-3D detection (normal build). The installed copy in `/Applications/MeedyaSuite` is older.
- **Not tested:** use by a person, playback, QuickTime Player, VLC, IINA, real recordings, large files, real Keychain prompts.
- **Waiting on the owner:** the Auro-3D file they believe they have, to test detection (#38), and whether a track that is "not checked" should stay unprotected (as built) or be protected; playing the two test joins in `build/owner-checks/` in QuickTime Player (#136), and the same question for HEVC with B-frames (#147); merging #61 and then the branch; trying the app; ASAF sample locations and iCloud spatial or immersive originals; whether adjacent sections of one file may be joined (D-035).
- **Other worktrees:** the Swift port is paused before implementation on `port/swift` in `../MacRemuxHelper-swift-port` (`61e9705`). `../MacRemuxHelper-hdr-merge` and branch `hdr-merge-trial` await the owner's approval to delete.
