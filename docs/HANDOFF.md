# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 4 December 2026.

- **Branch:** `feature/resizable-windows`, worktree `../MacRemuxHelper-apac`, pushed, from `main` (which now holds all the
  earlier work, the DMG tooling D-135 and the chapter editor). Not yet reviewed, no pull request. It makes the chapter editor
  and four other sheets resizable (D-136, click-through #295): `src/ResizableSheet.swift`, `tests/test_resizable_sheets.py`.
  Tested without a window only (sizing rules, a source inventory of every sheet, the Swift type-check); nobody has dragged a
  window. Opus review found the three content-sized sheets could open past the screen; fixed in `fbd1ed2` (fixed opening sizes, screen cap, top-left kept; probes measured it, still not reviewed again). Next: re-check by Opus, then the click-through (#295, now including the three formerly content-sized sheets).
- **Release DMG (D-135):** the DMG plus its `.sha256` are the published assets; the ZIP stays local and the notarisation record
  is not published (owner question pending: whether to remove the ZIP and record from the existing release; nothing deleted).
  Tested: `tests/test_dmg.py` (stand-in app, test-only skip switch refused by `--release`), `tests/test_notarisation.py`, the
  decision check. Run for real on build 68's stapled app in a scratch folder (not the main checkout): DMG notarised by Apple
  (submission `cdeabaa8-d643-4e70-99f2-3975773ab410`, Accepted), stapled, Gatekeeper `Notarized Developer ID`, app inside
  verified from a read-only mount. DMG SHA-256 `41874f5f9aed709c0b89e1168e61d0e88a5e122d376274dc64567b0645999a12`.
  Not yet done: a full `--release` build through the new step, and uploading the DMG to the release (owner approval).
- **Build 69 attempt (4 Dec 2026):** v0.21.0 build 69 built at `6ad52a3` (build ID `20261204-015846`) but NOT NOTARISED, no DMG: the notarytool profile `MWBMPartners-Notary` was not found on every try for about an hour. Full suite 1699 OK (3 skipped) and fresh-unzip checks passed. Unnotarised ZIP only in this worktree's `build/release/`; build 68 in the main checkout was not replaced. Needs the owner to re-store the profile, then rebuild.
- **Newest build:** v0.21.0 build 68 (build ID `20261203-180306`, source commit `a195d77`), notarised (submission
  `24e7dc37-8cd9-4063-8619-ce760a1f4104`, Accepted), stapled, and **published as the GitHub pre-release
  [v0.21.0-build68](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.21.0-build68)** (D-134, #291). ZIP SHA-256
  `9ab3cbb7fa2244444f49a9a1e49df159c0b2ca178bcd6b5e730f78a72b594061` (the local file in the main checkout's
  `build/release/` gives the same value). Fresh-unpack checks passed (signature, notarisation, MKVToolNix 104.0 under
  `env -i`, setup, a two-clip join). `build/release/` holds only the newest build, replacing an older one only if it is published or agreed discardable (D-137, D-138); the existing `previous-*` folders stay until the owner agrees to delete them. Later work needs a new build
  (run plan section 7; every notarised build that passes its checks is published as a pre-release, D-134).
- **Reviewed and not:** Opus reviewed the chapter editor, chapter pictures and picture work and the fixes were made; the
  SVG cleaner re-check found no serious problem. Not re-checked: the picture-rule fixes, the second chapter-picture
  re-check fixes, web-optimised edits (D-122) and the shape work (gaps in #215).
- **Tests:** last full run at `2bcb0f8`: 1671 tests OK, 3 skipped (`/usr/bin/python3` 3.9.6). Since then only focused
  tests ran. Swift is type-checked plus two window-less harnesses; no app launch, no playback, generated files only.
- **Settled, not open:** D-001 to D-138 in [decisions/README.md](decisions/README.md); search it before asking the owner.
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
- **Waits on the owner:** click-through of the resizable sheets (#295); deleting the old `build/release/previous-*` folders (D-137);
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
