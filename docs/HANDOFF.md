# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 6 December 2026.

- **Branch:** `feature/metadata-lookups` (from `main` at `a6f2cfd`), pushed, **not yet reviewed**, no PR. Plan:
  [plans/metadata-lookups.md](plans/metadata-lookups.md) (P1 to P4 built here; P5 language box and P6 Source tag are
  another builder's branch).
- **On this branch:** P1 no "(Side)" in generated audio titles (D-210, #369), a stored `eng` is valid in the language
  box (D-211, #374), TheTVDB credit as caption plus Metadata-tab link and first result pre-selected (D-212, #372);
  P2 the ": " retry for every catalog (D-213, #371); P3 automatic lookup, new `src/catalog_lookup.py` and
  `src/CatalogChoices.swift`, Settings, Catalogs, Automatic Lookup: when a lookup runs, which catalogs, and when it is
  not sure (ask and wait = default, hold for review, skip), sure and close matches with the thresholds in one place,
  a confident show remembered, Always Use These, a Needs review list in the Queue tab (D-214 to D-217, #370);
  P4 joins look up too, tags inside the joined file only (D-218, #370). Tests: `test_catalog_auto.py`,
  `test_catalog_choices.py`, `test_lookup_quick_fixes.py`, `test_join_lookup.py` (no network; stored replies in
  `tests/catalog_responses/`). Not run: the whole suite (this Mac's FFmpeg 9.1 breaks about 85 join and picture tests,
  #361); the app was never launched, no dialog or Settings window was clicked.
- **Next:** Opus review (P3 fully, P4, P1 and P2 short); owner click-through of the Settings choices, the pause
  question and the Needs review list; follow-up issue: library package (sidecars, NFO, artwork) for joined files.
- **Newest build:** v0.23.0 build 71 (build ID `20261206-192725`, source commit `0769fb5`), notarised and stapled on
  6 Dec 2026: app submission `907598d1-d26e-4b2d-8724-ff078b73b6b6`, DMG submission
  `2db94801-169e-4e34-ad61-6c5d71342be9`, both Accepted. `MeedyaMuxer-0.23.0-build71-macOS-arm64.dmg` SHA-256
  `645024569f05a2da14367672f5f17306f05f2fc740be5ab1ef2e8d4065c90085`; local ZIP
  `5cabd85938d259f2b7a128deb88bea5e01d2393e6a099122a5ed073af532a221`. Bundles MKVToolNix 104.0 (official DMG, SHA-256
  matched the pin). Checked: Gatekeeper `Notarized Developer ID` for the DMG and the app inside (read-only mount),
  signature, staple, version, build ID, `ImagePrepare`, no FDK, `--setup-tools`, two-clip join (fast start); DMG holds
  the app, an Applications link and the instruction picture, window settings point at it (read from files only). Full
  suite on `0769fb5`: 1813 tests OK, 3 skipped. App never launched, DMG window never opened in Finder. Installed in the
  main checkout's `build/release/` (D-137). **Published** as
  [v0.23.0-build71](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.23.0-build71) (DMG downloaded back,
  hash matches). Branch `fix/join-space-and-output-names` still **not independently reviewed**, no PR.
- **Replaced build 70** (v0.22.0, DMG `6b0c26203a16fa72fe0a0dd42cc904b2df131f8940eec5f4f49d01a714c2c588`, published
  and hash-checked first): its local files were moved, not deleted, to a session scratch folder (may be cleared).
- **Previous build:** v0.21.0 build 69 (source `6ad52a3`), published as
  [v0.21.0-build69](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.21.0-build69). Before replacing it,
  the downloaded DMG matched SHA-256 `b4c852491f3819865bac52eeb965c650475ff235035d1f1a741455c76096d722` and its app
  matched the local app and ZIP (D-138). Its local files were moved, not deleted, to a session scratch folder (may be
  cleared on reboot). The `previous-*` folders stay until the owner agrees to delete them.
- **Auto-updater (#304), build 71:** planned in [plans/auto-updater.md](plans/auto-updater.md), not built. Owner
  answers: their own website as the update source, test builds published without asking; decision files still to be
  written. Update address: `https://DL.MeedyaSuite.com/MeedyaMuxer/` (did not resolve on 4 Dec 2026). Waits on the
  owner to make it live, say how files are uploaded, and create the signing key.
- **Reviewed and not:** Opus reviewed the chapter editor, chapter pictures and picture work and the fixes were made; the
  SVG cleaner re-check found no serious problem. Not re-checked: the picture-rule fixes, the second chapter-picture
  re-check fixes, web-optimised edits (D-122) and the shape work (gaps in #215).
- **Tests:** full run at `2dda274`: 1720 tests OK, 3 skipped (`/usr/bin/python3` 3.9.6, scratch HOME and TMPDIR); no
  new file appeared in the real preferences folder. Swift: type check with the BuildApp list, window-less checks, and
  the real editor and trim player measured in windows never shown. No app launch, no playback, generated files only.
- **Settled, not open:** D-001 to D-153 in [decisions/README.md](decisions/README.md); search it before asking the owner.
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
  work; the unbuilt UX packages (P3-A, P3-B, P1-B, P3-C); the updater (build 71, #304) once the owner has given its details.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is
  the release procedure), [decisions/README.md](decisions/README.md), [PROJECT_PLAN.md](PROJECT_PLAN.md) (last section),
  [USER_GUIDE.md](USER_GUIDE.md). Finished plans: [plans/history/](plans/history/).
