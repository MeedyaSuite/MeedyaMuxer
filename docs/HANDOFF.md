# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 4 December 2026.

- **Branch:** `feature/player-and-suite-folder`, from `main` (which holds everything through build 69). Pushed; no pull
  request. Nothing on it is reviewed.
- **Release DMG (D-135):** published files are the DMG and its `.sha256` only; the ZIP and notarisation record stay local.
- **On this branch, built 4 Dec 2026 (plan [plans/player-and-suite-folder.md](plans/player-and-suite-folder.md)):** a
  much bigger player in the chapter editor and trim player (D-139, #297); the app offers to move itself into
  `Applications/MeedyaSuite` (D-140, #298, standing rule, approach confirmed by the owner); test programs no longer
  write preference files (#299). **Next:** the Opus review of both (WP-A6, WP-B5), fixes, then a version bump and build
  70 for a pre-release. No build was made from this branch and the app was never launched. Not possible offscreen:
  dragging or double-clicking a divider, VoiceOver, and anything in the real Applications folder (#302, #303).
- **Newest build:** v0.21.0 build 69 (build ID `20261204-015846`, source commit `6ad52a3`), notarised and stapled on
  4 Dec 2026 without a rebuild: app submission `185adbf5-b8f2-43b4-b46c-279ca7cfffed`, DMG submission
  `cdd098af-4d9c-48b1-832b-e245c99ea886`, both Accepted. `MeedyaMuxer-0.21.0-build69-macOS-arm64.dmg` SHA-256
  `b4c852491f3819865bac52eeb965c650475ff235035d1f1a741455c76096d722`; local ZIP (from the stapled app)
  `b7c61b373e19454b5793e3ef99d926df0cef76e18b743a5ca04c85626b48b646`. Checked: checksum file, Gatekeeper
  `Notarized Developer ID` for DMG and the app inside (read-only mount), signature, staple, version, build ID,
  `ImagePrepare`, Applications link. Installed in the main checkout's `build/release/` (D-137). **Published** as
  [v0.21.0-build69](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.21.0-build69) (downloaded back, hash matches).
  Full suite (1699 OK, 3 skipped) and fresh-unzip checks ran before notarisation, not repeated. App never launched.
  The notary profile was missing for about an hour earlier and has been intermittent.
- **Previous build:** v0.21.0 build 68, published as
  [v0.21.0-build68](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.21.0-build68) (D-134, #291). Before
  replacing it, the downloaded DMG matched SHA-256
  `41874f5f9aed709c0b89e1168e61d0e88a5e122d376274dc64567b0645999a12` and its app matched the local app and ZIP (D-138).
  Its local files were moved, not deleted, to a session scratch folder (may be cleared on reboot). The existing
  `previous-*` folders stay until the owner agrees to delete them. Later work needs a new build (run plan section 7).
- **Reviewed and not:** Opus reviewed the chapter editor, chapter pictures and picture work and the fixes were made; the
  SVG cleaner re-check found no serious problem. Not re-checked: the picture-rule fixes, the second chapter-picture
  re-check fixes, web-optimised edits (D-122) and the shape work (gaps in #215).
- **Tests:** full run at `854dc17`: 1720 tests OK, 3 skipped (`/usr/bin/python3` 3.9.6, scratch HOME and TMPDIR); no
  new file appeared in the real preferences folder. Swift: type check with the BuildApp list, window-less checks, and
  the real editor and trim player measured in windows never shown. No app launch, no playback, generated files only.
- **Settled, not open:** D-001 to D-140 in [decisions/README.md](decisions/README.md); search it before asking the owner.
  Documentation was brought up to date after build 68 (README, guide, project plan, run plan, resume guide, this file).
- **Open tracker issues, by theme (numbers only; the tracker has the text):**
  - Joins and exact starts: #91 to #123, #138 to #143, #146 to #181, #185 to #194, #195, #197,
    #200 to #209, #212 to #216.
  - Metadata, tags and formats: #124, #130 to #136, #144, #182, #184, #198, #199, #210, #211.
  - Loss notice and audio companions: #217 to #223 (design left: P3-A, P3-B, P1-B, P3-C in
    [plans/ux-design-217-219.md](plans/ux-design-217-219.md)); review fixes #224.
  - Web-optimised files: #225, #232, #235 to #240, #265.
  - Chapter editor: #227 to #231, #233, #241 to #264.
  - Chapter pictures and language tags: #266 to #279 (click-through #275).
  - Picture limits and conversion: #280 to #290 (macOS 13 #283, click-through #286).
  - Release and publishing: #291. Won't fix: #226.
  - Cross-repository: MeedyaSuite-specs #9 and #10, MeedyaPlayer #41 and #42, NetPLAYERapp #236 and #237, MeedyaConverter
    #561 and #562, MeedyaDL #1550, MeedyaManager #273 and #274, MeedyaSuite-core #136 and #137, MeedyaDB #6 and #7.
  - Many old issues keep a stale status label (`on a branch` where the fix is built); the labels are not yet tidied.
- **Waits on the owner:** whether to move the 81 leftover test settings files in `~/Library/Preferences`
  (`companion-check-*`, `loss-notice-check-*`, `sheet-size-check-*`) to the Trash (#299); click-throughs #302 and #303;
  click-through of the resizable sheets (#295); deleting the old `build/release/previous-*` folders (D-137);
  click-throughs of the chapter editor (#253), chapter pictures (#275), pictures (#286) and the
  pre-release checks (#196, with #189 and #194); a macOS 13 test machine (#283);
  worktrees: `hdr-merge` and `apac-main` folders removed on 3 Dec 2026 (clean, all commits on GitHub; branches kept);
  surplus branches and the `swift-port` and old checkout folders are all inside `main` now: remove only after the owner agrees;
  the questions #126, #147 and #179; confirming the pinned MKVToolNix signing team `H4MM26UAYB` (D-106) is the
  project's own; a final release, any tag on `main` and every deletion.
- **Next (no owner needed):** Opus re-check of the picture and chapter-picture fixes; Opus review of D-122 and the shape
  work; the unbuilt UX packages (P3-A, P3-B, P1-B, P3-C); then the next build and pre-release.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is
  the release procedure), [decisions/README.md](decisions/README.md), [PROJECT_PLAN.md](PROJECT_PLAN.md) (last section),
  [USER_GUIDE.md](USER_GUIDE.md). Finished plans: [plans/history/](plans/history/).
