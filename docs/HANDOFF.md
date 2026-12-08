# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 8 December 2026.

- **Branch `wip`** is the one shared work branch (D-222, D-223): protected from deletion, takes direct pushes. Version
  0.26.0, build 75 (D-225: the build number counts up for ever) is set in `BuildApp.command`.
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
- **Alpha build 74 (v0.25.0) is published** as the pre-release `v0.25.0-build74-alpha` (source `bc57302` on `alpha`, PR #453, D-283: one-build approval, not reusable). Notarised and stapled DMG and `.sha256` only. Not tested on screen by the assistant: MusicBrainz ticks, trim-unit alert, 3D rows, Settings title bar. **Build 75 (v0.26.0)** (D-285 approval, same two conditions as 74): 3D two-view video to MP4/MOV is copied whole with its descriptions and track names put back and checked (D-287, D-288; fixes build 74 faults #456, #457), plain refusals for MKV/WebM and unsafe layouts (#445), mixed 3D joins refused (#446), Qt Core version in the release record, #364 test fix (D-286), many #440 fixes. Not in 75: per-file Stereoscopic menu (#447, build 76), MOV frame-pack measurement (P5), whole-film copy test (#463). The Opus review found a packaging fault, now fixed (two_view_copy.py missing from the app copy list).
- **3D 4K support (#442, D-280, D-281):** only #443 is in build 74. #444 (keep MV-HEVC, Dolby Vision profile 20 and the Apple stereo boxes on MP4/MOV remux), #445, #446, #447 and #448 move to the build after 74. An unfinished first attempt sits uncommitted in the local scratchpad worktree `wp2-3d`; never commit it as it stands; the next build starts from it. Future options #449 to #451.
- **Waits on the owner:** the click-throughs and deletions listed in the tracker (#299, #302, #303, #295, #253, #275,
  #286, #196, #283); whether FFmpeg should later be bundled; any move to `beta`, `release-candidate` or `main`, any tag.
- **Settled, not open:** every decision in [decisions/README.md](decisions/README.md); search it before asking the owner.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is the
  release procedure), [RELEASE_CHANNELS.md](RELEASE_CHANNELS.md), [decisions/README.md](decisions/README.md),
  [USER_GUIDE.md](USER_GUIDE.md).
