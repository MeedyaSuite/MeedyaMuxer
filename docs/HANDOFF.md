# Handoff (current state only; overwritten, not appended)

## Where the work is
- Published: build 88 (v0.36.1-build88-alpha, from alpha commit a4482ac).
- Branch `b89` (0.37.0, build 89) is NOT published. By D-444 the owner tries the notarised test pair first. The pair is
  `MeedyaMuxer.app` and `MeedyaMuxerPlus.app` in the main checkout's `build/test/`, built from commit e9e2f65, both
  notarised and stapled. A release needs a fresh, explicit owner approval; D-435 and D-439 do not cover it.
- `b89` holds: the folder split `src/apple` + `src/engine` (D-440); the Live Activity (D-441, D-443; switch off by default;
  never seen on real hardware, the owner will check on a macOS 27.3 Mac); the Dolby Vision 7 to 8.1 fix for files with PGS
  tracks (D-442); the local FDK path fix. Branches `b89-pgs` and `b89-la` are merged into `b89`.
- Branch `b90-sing` (51ab026; sing-along text track from animated PGS, with our own subtitle writer: D-445 to D-452;
  issues #598, #601, #602, #604) is built and has passed two Opus reviews (serious findings fixed and re-checked);
  it is NOT in build 89 and waits for a later build. It has b89 merged in. Not tested: QuickTime Player, Apple TV, iOS,
  other discs; on the one real track 1.0% of lines keep only the picture and 22.6% have estimated letter splits.
- Fixed on `b89` after the final review: `tools/publish_release.zsh` and `tools/ocr_learn/collect.py` now read
  `app_build=` / `app_version=` from `BuildApp.command` (old literal form still accepted); tests cover the real file.

- Branch `b91-dvb` (D-456, D-457; issue #601): DVB subtitles. MKV keeps them unchanged; MP4/MOV get a text track keeping each
  line's colour and each part of a line's colour (per-word colours from `src/apple/pgs_ocr.swift`), SDH tracks keep their
  role (flag in MP4, Apple markers in MOV) and make no CEA captions, and a one-programme .ts with DVB now goes through the full
  workflow. Not reviewed yet. Measured on one 10-minute real BBC cut only; not played in QuickTime Player, Apple TV or iPhone;
  standard-definition DVB not tried; multi-programme .ts with DVB still plain-copied.

## Checked and not checked
- Full suite on `b89`: 4093 tests, 1 failure (the known x265 one, #603, which fails on alpha too).
- Checked: a real Profile 7 FEL 60 s cut converted to 8.1 and inspected (details in D-442).
- NOT checked: any window by hand; the Live Activity on a real 27.3 Mac; a real macOS 13 launch; a full-length film;
  MP4/MOV outputs of the 8.1 route with PGS.

## Next
1. The owner tries the test pair and approves or not.
2. Then: PR `b89` into alpha, merge, `./BuildApp.command --release` in a worktree on the merged alpha commit,
   `tools/publish_release.zsh`. Publish only the DMG and its `.sha256` (A17); the Plus build is never published (D-333).

## Open issues to know
#591, #595-#603, #582, #583, #590, #15, #602. (#594 was done by D-440.) Minor leftovers are collected on #599.

## Waiting on the owner
- Release approval for build 89.
- The GitHub Actions / pull request setting for MeedyaSuite-tools and FFmpeg-complete.
- Creating the private repository MeedyaSuite-tools-private.
- The Advanced Security trial.
- Nothing else is blocked on the owner. Decided and recorded 16 Dec 2026: build 90 (sing-along, `b90-sing`) may be published as an alpha pre-release after 89 is out and its checks pass (D-453); MeedyaSuite-core is at github.com/MWBMPartners/MeedyaSuite-core and the subtitle-writer note is MeedyaSuite-core issue #152 (D-454).
- Security PRs (D-455): #575 release-candidate, #574 beta and #572 main are merged (one at a time, checks green). #573 (alpha) is still open: after build 89 is on `alpha`, close it and recreate it on the new layout (its Bandit baseline lists old `src/` paths), watch its checks, merge it. Watch Dependabot's new grouped PRs (one per target branch, D-406).
