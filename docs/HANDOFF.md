# Handoff (current state only; overwritten, not appended)

## Where the work is
- Published so far: build 88 (v0.36.1-build88-alpha, from alpha commit a4482ac).
- Branch `b90-sing` is build 90 = version 0.38.0. It holds build 89's work (source split D-440, Live Activity D-441/D-443,
  Dolby Vision 7 to 8.1 fix D-442), the sing-along text track (D-445 to D-452), our own subtitle writer and DVB-Sub
  handling (D-456, D-457). Build 89 is skipped and was never published (D-458, D-459).
- Newest code commit: 49858d4, the Live Activity finishing work (#599, D-460): the last card says Stopped or Failed, and
  a new job name or waiting count refreshes the card. NOT reviewed yet, and NOT in the existing test pair in the main
  checkout's `build/test/`, which was built before it.
- Build 90 is NOT published: it waits for the owner to try a notarised test pair and give a fresh, explicit approval
  (D-444, D-453).

## Checked and not checked
- Full suite on 49858d4 (17 December, macOS 27.3): 4,170 tests, 19 skipped, 3 failures, none from this branch's work:
  `test_hidden_pictures.OpenGopTests` (#603), and two `test_ocr_step2.ReaderTests` (#617: macOS 27.3's text recogniser
  reads "Hello world" as "Hello word"; the same two fail on build 88's source).
- NOT checked: the Live Activity on a screen (this Mac now runs macOS 27.3, but the app was not launched); QuickTime
  Player, Apple TV and iPhone playback of the text tracks; standard-definition DVB; a multi-programme `.ts` with DVB; a
  full-length film; VobSub; any window by hand.

## For the next test build
- The inputs a macOS update had cleared from scratch are back, in the main checkout's git-ignored
  `build/tool-builds/b90-inputs-20261217/`. Export before `tools/make_test_build.zsh` (with D = that folder, absolute):
  `MEEDYA_FFMPEG_LGPL_BUILD=$D/ffmpeg-lgpl-9.1-macos-arm64`, `MEEDYA_FDK_BUILD=$D/fdk-new`,
  `MEEDYA_ANALYSIS_HELPER_BUILD=$D/meedya-analysis-block`, `MEEDYA_ANALYSIS_HELPER_NOTICES=$D/helper-notices`.
- Set `MEEDYA_FDK_BUILD`: the script's default, `build/tool-builds/fdk`, is an older FFmpeg with no `ffprobe-fdk`.

## Next
1. Opus review of 49858d4 passed (small findings on #599). The new notarised test pair is blocked (below); a signed,
   NOT NOTARISED build of 25b2457 is in this worktree at `build/MeedyaMuxer.app`. Once unblocked, run `tools/make_test_build.zsh`.
2. On approval: PR `b90-sing` into alpha, merge, release build on the merged commit, `tools/publish_release.zsh` (A17;
   the Plus build is never published, D-333). Then security PR #573 (D-455).

## Open issues to read
#591, #595 to #617.

## Waiting on the owner
- The notarisation profile MWBMPartners-Notary is gone from the keychain since the macOS 27.3 update; the owner re-adds it (A16).
- Release approval for build 90.
- The GitHub Actions / pull request setting for MeedyaSuite-tools and FFmpeg-complete.
- Creating the private repository MeedyaSuite-tools-private. The Advanced Security trial.
- DVB and VobSub sample files are welcome.
