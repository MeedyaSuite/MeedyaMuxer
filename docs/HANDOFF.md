# Handoff (current state only; overwritten, not appended)

## Where the work is
- Published so far: build 88 (v0.36.1-build88-alpha, from alpha commit a4482ac).
- Branch `b90-sing` is build 90 = version 0.38.0 (set in `BuildApp.command`: `app_build=90`, `app_version=0.38.0`). It holds
  build 89's work, the sing-along work and the DVB-Sub work, all merged. Build 89 is skipped and was never published
  (D-458, D-459). Build 90 is NOT published: by D-444 and D-453 it waits for the owner to try the notarised test pair
  (`MeedyaMuxer.app` and `MeedyaMuxerPlus.app` in the main checkout's `build/test/`) and give a fresh, explicit approval.
- What is new since build 88:
  - the source split into `src/apple` and `src/engine` (D-440; no change to the built app);
  - the Live Activity add-on for macOS 27.3 and later (D-441, D-443; off by default);
  - the Dolby Vision Profile 7 to 8.1 fix for files with PGS tracks (D-442);
  - the sing-along text track from animated PGS, colours kept, brighten setting on by default (D-445 to D-452);
  - our own self-contained subtitle writer;
  - DVB-Sub handling (D-456, D-457): kept as-is in MKV; coloured text in MP4/MOV; the SDH role kept; colour changes
    inside a line; a one-programme `.ts` with DVB now gets the full workflow.

## Checked and not checked
- Checked on this head: the decision register check prints OK; guide tests green; `zsh -n` on `BuildApp.command`; every
  engine and tools `.py` parses; the 51-file Swift app list type-checks against the 27.3 SDK with and without
  `-D MEEDYA_LIVE_ACTIVITY`; `src/apple/pgs_ocr.swift` type-checks; `tests/test_publish_release.py` and `tests/test_dmg.py`.
- The FULL suite for build 90 is still to be run. The two fixes from the Opus review are now in (commit e69f8b8: the
  first MP4/MOV picture description carries the first part's own shape; commit a5e4a67: a sing-along track beside another
  subtitle track saves, the check allowing only FFmpeg's empty end markers). Both were run for real and have unit tests in
  `tests/test_b90_fixes.py` (9 tests, green); the picture-shape and sing-along test files were re-run and are green.
  Neither fix has been reviewed yet.
- Known failure: `test_hidden_pictures.OpenGopTests` (#603; fails on alpha too).
- NOT checked: the Live Activity on a real macOS 27.3 Mac (this machine runs 27.2); QuickTime Player, Apple TV and
  iPhone playback of the text tracks; standard-definition DVB; a multi-programme `.ts` with DVB (still plain-copied);
  a full-length film; VobSub; any window by hand.

## Next
1. The owner tries the test pair and approves or not.
2. Then: PR `b90-sing` into alpha, merge, `./BuildApp.command --release` in a worktree on the merged alpha commit,
   `tools/publish_release.zsh`. Publish only the DMG and its `.sha256` (A17); the Plus build is never published (D-333).
3. Security PR #573 (alpha): after build 90 is on `alpha`, close it and recreate it on the new folder layout (its Bandit
   baseline lists old `src/` paths), watch its checks, merge it (D-455). #572, #574 and #575 are already merged.

## Open issues to read
#591, #595 to #614.

## Waiting on the owner
- Release approval for build 90.
- The GitHub Actions / pull request setting for MeedyaSuite-tools and FFmpeg-complete.
- Creating the private repository MeedyaSuite-tools-private.
- The Advanced Security trial.
- DVB and VobSub sample files are welcome.
