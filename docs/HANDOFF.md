# Handoff (current state only; overwritten, not appended)

## Branch `b92-disc-angles` (disc angles, issue #635, plan `docs/plans/disc-angles-and-seamless-branching.md`)
- Stage 1 built, not yet reviewed: test-only disc makers in `tests/disc_fixtures/` (tiny DVD with angles, seamless branch, command and chained titles; tiny Blu-ray; harmless protected-looking copies), self-tests `tests/test_disc_fixtures.py`, and cross-checks `tests/test_disc_crosscheck.py` (D-479: installed libdvdread via ctypes, libbluray `bd_list_titles`/`bd_info`, `mkvmerge -J`; test-time only, plain generated discs only). Spec-check fixes applied (title type bit 0x40, chain entry byte, VMG attribute table, DSI next/prev unit, slice categories, PCI times, CLPI entry-point map). Next: stage 2 (Blu-ray reading).
- Stage 2 (Blu-ray reading) built, not yet reviewed: `src/engine/disc_bluray.py` (one module: MPLS/CLPI/index/movie-object parsers, protection verdict, `describe_disc`, `mounted_image`); tests `tests/test_disc_bluray.py` (32, incl. libbluray `bd_list_titles` cross-check on our own disc and a real ISO mount). Not added to BuildApp.command (nothing imports it yet). Plan names `disc_source`/`disc_protection`/`bd_playlist`/`disc_paths` were folded into this one file by the stage brief. Not checked: no real disc; per-playlist "may choose scenes" is disc-level only (BD-J, or movie-object commands with more than one distinct playlist); movie-command opcodes are not decoded.
- Stage 3 (DVD reading) built, not yet reviewed: `src/engine/disc_dvd.py` (IFO/VMG/VTS parsers, `DvdDisc` with the slice-by-slice angle walker `angle_runs`/`walk_cell`, `read_runs`, scrambling-mark verdict, `describe_disc` in the same top-level shape as the Blu-ray reader; DVD names: version id `titleNN`, item `clips` = cell name `vtsNN-vobN-cellN`, `missing_cells` also under `missing_clips`); tests `tests/test_disc_dvd.py` (libdvdread cross-check of titles, chains, cells, cell address table and every DSI; per-angle byte-exact reads; protected copy refused after a few sample reads; padding disc not refused; truncated/damaged IFOs; per-piece cell address table variant; real ISO mount). Not added to BuildApp.command (nothing imports it yet). Not checked: no real disc; real command opcodes are not decoded (any pre/post/cell command marks "may choose scenes"); playback-mode byte read at 0xA2 (libdvdread layout; the plan says 0xA3); multi-title-set discs and VOBs split over several files are untested; audio/subtitle stream ids for extraction are left to stage 4.
- Not done / open: no real disc (stage 8); `index.bdmv` is a stub (libbluray says "incomplete image"); cell address table has one spanning entry per interleaved cell (open question: one per contiguous piece); libdvdnav not run.

(Older handoff for `b91-crop` follows.)

## Where the work is
- Branch `b91-crop` (from `b90-sing`) builds issue #618 (black-bar and crop hints, plan `docs/plans/build91-crop-hints.md`). Stages 1 to 8 are built,
  pushed, and Opus-reviewed in pieces (stages 4 to 8 and the #620 fix pass: no serious problem left). Decisions D-462 to D-473.
- Settings (Pictures, all off by default): copy picture-area signals into `.meedyameta`; **Hide the black bars for the whole film** (D-465, `display_write.py`);
  **Add Dolby Vision picture-area data (Level 5)** (D-466, `dv_level5.py`); **Add picture-shape flags (AFD)** (D-467, `afd.py`). The sheet **Black Bars in
  This Video** (`BlackBarsInVideoSheet.swift`) saves confirmed stretches. D-472: the Matroska minimum-cache setting is dropped without asking (reviewed, clean).
- Build 91 = this branch (0.38.0, `app_build=91`, D-474). Build 90 is skipped and never published (89 is skipped too; numbers only count up, A18). Build 91 carries all of
  `b90-sing` (Live Activity, DVB-Sub, sing-along, the build 89 work; `b91-dvb` is inside it) plus the crop-hints work, tested as one. `b91-fix` is inside this branch.
  Nothing from `b90-sing` or this branch is in `alpha` yet. Publishing waits for the owner to try the notarised test pair and approve (D-444, D-453, D-458).

## Next
1. Owner re-adds the notary profile: `xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <their Apple ID> --team-id Y5XK559SV9` (never typed for them).
2. Notarised test pair: `tools/make_test_build.zsh` from this worktree, with (M = the MAIN checkout's `build/tool-builds/b90-inputs-20261217`):
   `MEEDYA_FDK_BUILD=M/fdk-new`, `MEEDYA_FFMPEG_LGPL_BUILD=M/ffmpeg-lgpl-9.1-macos-arm64`, `MEEDYA_ANALYSIS_HELPER_BUILD=M/meedya-analysis-block`,
   `MEEDYA_ANALYSIS_HELPER_NOTICES=M/helper-notices`. `MEEDYA_MEDIAINFO_BUILD` and `MEEDYA_IAMFDEC_BUILD` default to `mi79` and `iamfdec-out` in the main checkout's
   `build/tool-builds/`. Result goes to the main checkout's `build/test/` (normal app and private Plus copy). Run `--dry-run` first to check the folders.
3. Owner tries the pair (Live Activity on a 27.3 Mac, the sheet and Settings, replace-the-original, a job that drops a video track, real broadcast AFD, a real Dolby Vision 7 to 8.1 plus Level 5 job).
4. On approval: PR `b91-crop` into alpha, release build, publish (A17). Then the recreated alpha security PR (#573, D-455).
5. Leftovers: issue #621 (small findings, items left on purpose), #618, #619 (discs, D-469/D-470/D-471).

## Tracker (18 Dec 2026)
- Full issue audit applied: 362 open, 246 closed. Old "on main (checks open)" issues were closed as done; the leftover checks are listed on #196. Labels: `status: published (checks open)`, `status: on a branch`.
- Old branches: 86 GitHub branches are inside `alpha` and listed for deletion in the branch audit (scratch `branchaudit/delete-candidates.txt`); deletion is blocked by an auto-mode rule and left to the owner.

## Not checked
- The sheet, Settings and queue rows have never been seen on screen; no real player or television. Full suite (4316 tests, 18 Dec 2026): known failures #603 and #617 only, plus two that were looked at. `FramesThatCannotBeTaken` was a real fault, now fixed: the packet check (`chapter_save.packet_digest`) let FFmpeg shift times by the file's start, so a copy that gained a hidden picture track starting at 0 looked changed; it now uses `-copyts`. `test_ordinary_reading_failing_does_not_crash_the_job` did not fail in 20 runs alone or 5 runs with its module; the earlier failure is put down to the full disk and load, not a code fault. Review fixes (Opus found two serious problems in the first fix): (a) the AFD Setting alone no longer counts as a change (`afd.would_change`), so trimmed or joined MP4/MOV files are not refused when no black-bar stretch is confirmed; (b) `-copyts` in the packet check is now used only for the MP4/MOV route (`keep_times`), because the Ogg/FLAC/MP3 rewrite moves a late start to 0 and would be refused. Tests added for both. Wider run (424 tests: chapter, hidden pictures, AFD, sing-along, guide, module list) passes except `OpenGopTests.test_leading_pictures_that_can_be_decoded_still_count`, which also fails at 9a45a65 (earlier than all this work), so it is not caused by it and is not yet looked into. Decision check OK. The full suite has not been re-run after the fix.
