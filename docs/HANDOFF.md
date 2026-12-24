# Handoff (current state only; overwritten, not appended)

## Where the work is
- **Branch `b98-ux-fixes`** (from `origin/b97-test-build`, build 97 code), pushed, NOT YET REVIEWED, no build made. Work done: D-517 (ALAC copy for a speaker-label-only rename, enabled with a note; tracker MeedyaSuite/MeedyaMuxer #4), the late-start ALAC check fix (`decoded_pcm_hash` reads every stored sample of a written MP4 or MOV), Advanced moved to each file's row and right-click menu, review faults F1 to F5, wording and plural fixes, the DTS-HD substream flag no longer refuses an Eclipsa (IAMF) copy. Tests: `tests/test_audio_companions_219.py` (`SideSurroundLabelTests`), `tests/test_b98_ux.py`, `tests/test_disc_wiring.py`, `tests/option_rules_check.swift`, `tests/test_iamf_worker.py`. Next: independent review (Codex), then fold into the next test build.
- Branch `b92-test-build` (also merged from `b95-test-failures`), HEAD `db3b4eda`. Not yet reviewed.
- **Build 101 (version 0.38.0)** is being made as a notarised internal test build, normal app and the private Plus copy, in the main checkout's `build/test/`, NOT YET VERIFIED. Builds 97 to 100 are kept under `build/test/` (`build97`, `build98`, `build99`, `build100`). Build 100 had the MKV ambient-viewing-environment box fault (the side data check failed on MKV output); it is fixed in build 101 by commit `23369d65`. Build 94 was never made.
- Full test suite on the full Plus FFmpeg: 4980 tests OK, 4 skipped (2 need the zscale mirror, 2 need `MEEDYA_3D_SAMPLE`).

## Build 102 work, steps S5 to S7 (branch `b102-build`, from `origin/b99-build`), NOT YET REVIEWED, no build made
- S5 (D-524, D-525): Batch Defaults in six open/close groups with "N on" summaries (`OptionGroups.swift`, `OptionControls.swift`); choices remembered between launches except trash/replace (`BatchMemory`, `QueueOptions.startingBatch`); Save as My Defaults and Reset; the reset in `enqueue` removed. HDR choices are not remembered. Tests: `tests/test_option_groups.py`, `tests/option_groups_check.swift`, `tests/test_option_defaults.py`.
- S6 (D-526): `inspect` publishes each file as it is read, shows "Reading X (3 of 20)", has Stop Reading (ends only the app's own reader by handle); `--queue-inspect` is in the engine's STOPPABLE_COMMANDS. Finished rows are usable while others are read; Batch Defaults and Add to Queue still wait. Test: `tests/test_reading_queue.py`.
- S7 (D-520): `FileReadiness.swift` badges (Reading / Ready / Needs attention / Failed), reasons kept per file, fixes Use MKV for This File and Try Again. Tests: `tests/test_file_readiness.py`, `tests/file_readiness_check.swift`.
- NOT RUN: no GUI use of any of this; no real Stop Reading run on a long read; no VoiceOver check.

## Build 97 work (branch `b97-label-loss`, from `b96-join-fixes`)
- D-515: a clip strictly shorter than the one being matched may lose label-only sound labels (dialogue level, service type, mixing level, room type, copyright) when the person agrees. Not yet reviewed; no build made. Tracker: #661.

## Decisions landed (D-499 to D-511)
- D-499: the Plus FFmpeg has every component, and all tests run against it.
- D-500: it also has libass, libbluray and SRT; same rule binds MeedyaConverter.
- D-501: every internal QA build of every MeedyaSuite product carries every FFmpeg component.
- D-502: ffmpeg-complete is the private home of the full FFmpeg builds.
- D-503: ffmpeg-complete watches FFmpeg releases and builds all platforms; apps fetch from it.
- D-504: it is fully automated, never more than 7 days behind.
- D-505: builds wait at least 7 days after a release and are made within 30 days.
- D-506: rules realigned: releases in the repo, no drafts; public builds stay in MeedyaSuite-tools; Mac builds first.
- D-507: every release has notes listing each component, version, platform and release-notes link.
- D-508: the Plus always includes libdvdcss.
- D-509: libdvdcss is built and packaged with the full FFmpeg in ffmpeg-complete.
- D-510: camcorder .MOD/.TOD/.EVOB files are opened as video, never guessed from the name.
- D-511: JVC .TOD files are transport streams; only .MOD and .EVOB are program streams.

## NOT verified
- No GUI use. No real CSS-protected DVD decryption. No run on a Mac without Homebrew.
- Swift side of the .MOD/.TOD fix was only type-checked.
- No independent Codex review.

## Waits on the owner
- Publishing builds 91 / 95 needs explicit approval (nothing published, tagged or merged).
- FFmpeg-complete branch `internal-only-licence-status`: open a PR?
- MeedyaSuite-tools #39 plan.
- The 86-branch delete script awaits approval.
- Leftover scratch folders to clean by hand.

## Known trap
`tools/make_test_build.zsh` defaults `MEEDYA_FDK_BUILD` to the old FDK-only build 93 FFmpeg (`build/tool-builds/fdk`), which overrides BuildApp's newer fallback. Until fixed (issues listed in #674), pass `MEEDYA_FDK_BUILD=<main checkout>/build/tool-builds/plus-ffmpeg-full` so the full Plus FFmpeg is bundled.
