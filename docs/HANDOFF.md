# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 9 December 2026.

## RESUME HERE (9 December 2026, written before a system reboot)

- **Build 78 (v0.28.0) is NOT yet merged to alpha, built or published.** Approval is D-295 (owner: "i approve this and the upcoming build 78"): needs (a) the full test suite passing and (b) Opus reviews with no serious problem. (b) is done: Opus reviewed b78-e and b78-f, "no serious problem"; the smaller findings are issue #484.
- **State:** branch `wip` is pushed (version bump commit `a9c1f64`: BuildApp.command 0.28.0 / build 78, run-plan section 7, this handoff). Nothing has been done on `alpha` yet.
- **Full test run (a) PASSED on `wip` at `a9c1f64`** (9 Dec): 240 modules, all OK once the disk had free space (a first run on a full disk showed 6 false failures; rerun each, all OK; `test_check_comment_coverage` and `test_check_comments_only` print FAIL lines by design but report OK). Both D-295 conditions are met.
- **Next steps, in order:** (1) `xcrun notarytool history --keychain-profile MWBMPartners-Notary` (it worked on 9 Dec after the owner re-saved it; it has vanished 4+ times; if it fails ask the owner with AskUserQuestion, never touch credentials). (2) Suite already passed; only rerun the modules you touch. (3) Open PR `wip` to `alpha` (body ends with the Claude Code line), merge it per D-295. (4) Build immediately: clean checkout of `origin/alpha`, `BuildApp.command --release`, MKVToolNix 104.0, `MEEDYA_MEDIAINFO_BUILD` staged from the build 77 app, DMG `MeedyaMuxer-0.28.0-build78-macOS-arm64.dmg`, then `tools/publish_release.zsh --dry-run`, then publish tag `v0.28.0-build78-alpha` as a pre-release (DMG and .sha256 only). Notes in plain English; model: build 77 notes. (5) Copy the DMG to the main checkout's `build/release/`, update this handoff, close #478, #479, #481 (comment on #442).
- **Release notes must say not tested:** the app GUI was never launched; the Settings switch for checking cloud files was never clicked and the second-eye check was not measured on a real cloud file; the Avatar film full copy is untested; #480 (writing MKV second eyes) is parked.
- **Open follow-ups:** #484 (review minors), #455 (report to MKVToolNix, needs owner approval), #472, #473, #474, #475, #476, #480, #482, #483. Local branch/worktree `mm1` (MacRemuxHelper-mm1) is left in place pending the owner.
- **Disk:** it was 100% full on 9 Dec; about 67 GB of throw-away scratch folders were deleted with owner approval (119 GB free after). Keep an eye on free space before building.
- **Standing rules:** Opus plans and reviews, Sonnet builds; push only to `wip`; merges to channel branches and deletions only with owner approval (D-295 covers this one build only).

  0.28.0, build 78 (D-225: the build number counts up for ever) is set in `BuildApp.command`; build 78 is being merged to alpha and published (D-295); build 77 is the last published.
  0.27.1, build 77 (D-225: the build number counts up for ever) is set in `BuildApp.command`; published as build 77.
- **Build 73 (v0.24.1)** goes from `wip` to `alpha` by an ordinary merge the owner approved on 7 December 2026, is built
  from `alpha`, notarised and published as a GitHub pre-release with tag `v0.24.1-build73-alpha` (D-134, D-175).
  What is new over build 72: the window label shows the version and the build number, the build time moved to the
  tooltip, the Run Log and reports (D-224). Nothing else in the app changed.
- **Build 72 (v0.24.0)** was published as the pre-release `v0.24.0-build72`; `main` and `alpha` were at `9f72232` before
  this merge. `main`, `beta` and `release-candidate` are not touched by build 73.
- **Not yet done:** an Opus review of the whole 0.24 line; the app has not been launched with the new label.
- **`.meedyameta` sidecar:** draft spec, schema and vectors in [specs/README.md](specs/README.md) (D-248 to D-263);
  next is the reader and writer, #408; umbrella #406.
- **Chapter times to the nanosecond (#390, D-235, D-236, D-278):** WP1 to WP6 are built (worker rounding, writers, editor,
  players, join chapters kept exact, Run Log note when FFmpeg rounds a remux). The editor always shows nine places; the
  output's rounding shows only in the "saved as" note. Not yet done: an Opus review (WP8); the app has not been launched.
- **MusicBrainz music lookup (#391, D-242 to D-246):** the worker side is built (client, matching, record, tag writers,
  cover art, job wiring). The app side (WP7) is built: the **MusicBrainz (music)** tick in Settings, Catalogs (ticked by
  default, sent as `music`), the per-file **Look Up Music (MusicBrainz)** tick for audio exports (ticked by default, to turn it off; greyed when
  Settings is unticked and for OGG, #395; sent as `lookup`), the credit links, and the User Guide section. Not yet done: the Metadata tab "Look Up & Tag…" for music,
  concert-video tagging in joins (both listed in #435), an Opus review, and launching the app.
- **Alpha build 77 (v0.27.1) is published** as the pre-release `v0.27.1-build77-alpha` (source `cc404fc` on `alpha`, PR #477, D-292: one-build approval, not reusable). DMG `MeedyaMuxer-0.27.1-build77-macOS-arm64.dmg`, sha256 `ec2378b0e7c1812aa3ba704a35582e2201d87eebab27f9d3fce485c5c37503cc`; app and DMG notarised and stapled; the release carries the DMG and `.sha256` only; Qt Core 6.11.2. Full suite passed (234 modules, 2,970 tests); Opus reviews found no serious problem. Holds: #467 (D-293), #468, #469, #471 (D-294), Stop wording and fail-closed protection marker (#321, #475), chapter fixes (#263, #427, #439), sub-chapter snapping sent by the app with a fallback notice (#426/#474; never clicked), music tag fixes (#435, #264), #238/#239, new tests (#324, #440). `build/release/` in the main checkout now holds build 77. Not tested: nobody has launched or clicked the app. **Next, build 78** needs a new owner approval; candidates: #472, #473, #476 follow-ups, #455 (report to MKVToolNix, owner approval), click-through feedback.
- **Alpha build 76 (v0.27.0) is published** as the pre-release `v0.27.0-build76-alpha` (source `d737670` on `alpha`, PR #470, D-289: one-build approval, not reusable). Holds: per-file Stereoscopic choice in the Queue (#447), frame-packed layouts into MOV with the `pack` box (D-290, #462), Opus join refusal wording (#454, D-291). The Queue menu has never been seen on screen. The Apple notary login vanished from the keychain three times on 8 December and was re-saved by the owner each time; check `xcrun notarytool history --keychain-profile MWBMPartners-Notary` first before any build. **Next, build 77** needs a new owner approval: #469 (choice ignored for non-MKV/MP4/MOV sources), #467, #468, #455 (report to MKVToolNix, owner approval), MP4 `pack` box (new issue), click-through feedback.
- **Alpha build 75 (v0.26.0) is published** as the pre-release `v0.26.0-build75-alpha` (source `60cd6b1` on `alpha`, PR #466, D-285: one-build approval, not reusable; build 74 was `v0.25.0-build74-alpha`, D-283). Notarised and stapled DMG and `.sha256` only; the release record carries the Qt Core version (6.11.2). What it holds: 3D two-view video to MP4/MOV copied whole with descriptions and track names put back and checked (D-287, D-288; #456, #457), plain 3D refusals (#445), mixed-3D join refusals (#446), the #364 test fix (D-286), many #440 fixes. Tested on generated two-view files and a faithful slice only; the 58.6 GiB film was not copied (#463); nobody has launched the app GUI. **Next, build 76** needs a new owner approval to go from `wip` to `alpha`; scope: per-file Stereoscopic menu (#447), MOV frame-pack measurement (P5, #445/#462), Opus minor notes on #445 and #440, #454 (Opus joins with end padding, may affect users), click-through feedback.
- **3D 4K support (#442, D-280, D-281):** only #443 is in build 74. #444 (keep MV-HEVC, Dolby Vision profile 20 and the Apple stereo boxes on MP4/MOV remux), #445, #446, #447 and #448 move to the build after 74. An unfinished first attempt sits uncommitted in the local scratchpad worktree `wp2-3d`; never commit it as it stands; the next build starts from it. Future options #449 to #451.
- **Cut Opus join refusal (#454, D-291):** a cut Opus join whose copy-unchanged MKVToolNix run fails stays refused; the message now names the clip and the cause and no false FFmpeg line is shown. Not yet reviewed.
- **Waits on the owner:** the click-throughs and deletions listed in the tracker (#299, #302, #303, #295, #253, #275,
  #286, #196, #283); whether FFmpeg should later be bundled; any move to `beta`, `release-candidate` or `main`, any tag.
- **Settled, not open:** every decision in [decisions/README.md](decisions/README.md); search it before asking the owner.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is the
  release procedure), [RELEASE_CHANNELS.md](RELEASE_CHANNELS.md), [decisions/README.md](decisions/README.md),
  [USER_GUIDE.md](USER_GUIDE.md).
