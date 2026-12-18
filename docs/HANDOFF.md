# Handoff (current state only; overwritten, not appended)

## Where the work is
- Branch `b91-crop` (from `b90-sing` at 6d63830) builds issue #618: black-bar and crop hints. Plan:
  `docs/plans/build91-crop-hints.md` (eight stages). Stages 1 to 8 are done and pushed to `origin b91-crop`. NONE of it is reviewed yet. Stage 4 is 45a8ae8; before it c06df25 fixed the
  time origin of stage 3 runs (file start, not the video track's start). Stage 5 (review sheet) is on the branch after it; stage 6 (whole-film crop, D-465) is after that; stage 7 (Dolby Vision Level 5, D-466) is after that; stage 8 (AFD, D-467) is after that. All eight stages are built; the Opus review of the whole branch is next.
- Stage 1 (b890ae7): D-462 (the owner's "1-4" read as reading, detecting, confirming and three narrow writes into a new
  copy; supersedes D-461 in part) and D-463 (shape of `com.meedyasuite.display`); spec `docs/specs/meedyameta.md` 13.6.
- Stage 2 (7f61b07): `src/engine/display_section.py`, `set_display_section` in `meedyameta_write.py` (with a read-back
  check, reason `verify-failed`), carrying the section into the output's entry for a remux or trim, vector v11.
- Stage 3: `src/engine/display_signals.py` (MKV crop, MP4 clap, AFD, Dolby Vision Level 5), six Properties rows, the
  Setting "Copy picture-area signals into the .meedyameta file" (Settings, Pictures; off by default).
- After the Opus review two serious faults were fixed: the schema no longer checks the display section (a bad one is kept and
  the file stays readable), and AFD counting no longer doubles pictures in streams that have their own delimiters (TS, and files
  made from one); picture times now start from the file's start. Each is its own commit on `b91-crop`.
- Build 90 (`b90-sing`) is still unpublished and waits for the owner (D-444, D-453); see that branch's handoff.

- Stage 4 (D-464): `cropdetect` in the picture pass (signal store version 2, so old stores and old kept summaries are not found),
  `src/engine/letterbox.py`, worker command `--find-black-bars`. Added `display_section.py`, `display_signals.py` and `letterbox.py` to
  the `BuildApp.command` copy list (the first two were missing, so a built app would not have started the worker).
- Picture pass cost of cropdetect on a 100 s 1280x720 clip: 2.07 s without, 2.05 s with (three runs each, within noise).

- Stage 5 (D-464): worker command `--save-black-bars` (`letterbox.save_black_bars_job`, writes ticked stretches as confirmed `detected`
  runs through `display_section.save`); Swift `src/apple/BlackBarsInVideoSheet.swift` (sheet **Black Bars in This Video**, progress and Stop
  inside the sheet, tick boxes unticked, **Keep as It Is** default, only **Save Ticked Stretches** writes); the **Find Black Bars…** button
  is in the Properties row in `MacRemuxHelperApp.swift` (the Properties view file draws no controls), shown when the file has a video section.
  Guide: "Finding black bars" under Black bars and picture area. Sheet added to the resizable-sheet inventory and guide coverage lists.

- Stage 6 (D-465): Setting **Hide the black bars for the whole film** (Pictures, off; `MEEDYA_HIDE_BARS_WHOLE_FILM`), engine `src/engine/display_write.py`
  (`whole_film_crop`, `write_mkv_crop` via mkvpropedit with display size kept, `write_mp4_crop` via `hdr_metadata.set_mp4_clap`), run inside `_remux`
  before the fast-start step on the temporary new file; queue row text from the inspection member `hideBars`. Read-back differs = job stops, nothing saved.
  Added to the `BuildApp.command` copy list. One Setting only: no per-file or Batch Defaults switch (plan deviation).

- Stage 7 (D-466): Setting **Add Dolby Vision picture-area data (Level 5)** (Pictures, off; `MEEDYA_DV_LEVEL5`), engine `src/engine/dv_level5.py` (rules, stored-order mapping by picture time, edit, read-back), `edit_rpus_level5` in `remux_helper.py` beside `convert_rpus_to_81` (which now takes an optional `active_area` so profile 7 + Level 5 is ONE editor run), `ops['level5']` in `hdr_metadata.py`, queue row from inspection member `dvLevel5`. The worker adds the request in `run_native_job` (no Swift per-file switch, as D-465). Finished file read back with dovi_tool; mismatch saves nothing. Also fixed `display_signals.level5_runs` (dovi_tool lists pictures in shown order, not stored order).

- Stage 8 (D-467): Setting **Add picture-shape flags (AFD)** (Pictures, off; `MEEDYA_AFD`), engine `src/engine/afd.py` (SEI writer, code mapping, per-picture codes, read-back), `stage_afd_video` / `stage_afd_for_job` / `afd_inspection` in `remux_helper.py` (runs after any HDR step on its result, registered in `hdr_staged` with an `afd` member; AFD-only entries have `result` None), `read_video_track`/`rewrite_mp4_samples` gained `allow_h264` (off for old callers). Every picture gets a code (stretch code, else 8); read back with `display_signals.afd_scan` and compared with the plan; mismatch saves nothing. Queue row "AFD flags (track 1)". One Setting, no per-file switch (as D-465/466).

## Checked and not checked
- Stage 8: `test_afd` (15, incl. Apple decode of every picture for H.264/HEVC MP4 and MOV, and Level 5 + AFD in one job to MP4 and MKV: SEI bytes, emulation prevention, placement, code mapping, B-frame mapping, reasons, H.264 and HEVC to MKV and MP4 with packets/times/flags equal to a job without the Setting and (MP4) to the source, source byte-identical, MP4 made from a TS with its own delimiters, existing AFD kept, wrong read-back saves nothing, no stretch, Dolby Vision HEVC keeps every RPU unit) plus display/dv/letterbox/guide/build-list tests pass; Swift type-checks both ways. SWITCH NOT SEEN ON SCREEN. NOT tried: any real film, QuickTime Player itself, VLC, mpv, Plex, Infuse, any television, trim with AFD, a real Dolby Vision/HDR10+ film (only the generated Dolby Vision clip), MPEG-2, the full suite.
- Stage 7: `test_dv_level5` (17: rules, B-frame mapping, staged edit with other RPU fields unchanged, MKV and MP4 whole jobs, profile 7 with 8.1 in one run, existing Level 5 kept, wrong read-back saves nothing), display_section/signals/write, letterbox, hdr and dv81 tests, option rules, picture metadata, guide, build list pass; Swift type-checks both ways. SWITCH NOT SEEN ON SCREEN; no real Dolby Vision film; no Apple decode check of the MP4; TS is not an output container; trim with Level 5 untested; full suite not run.
- Stage 6: `test_display_write` (17, incl. real `remux` runs with the Setting off and on, MKV and MP4), display_section, display_signals, letterbox, guide
  coverage, user guide, build list, black bars sheet, option rules, live activity, main window layout tests pass; Swift type-checks both ways. THE SETTING AND QUEUE ROW HAVE NOT BEEN SEEN ON SCREEN. Not tested: real films, Apple or any player, `tools/applecheck.swift` decode of the cropped MP4, a moov-first output (refused with a Run Log line), a package job, the full suite.
- Passed: `test_display_section` (22), `test_display_signals` (20), the meedyameta, chapter_summary, properties, picture_bars,
  guide and trim tests, the decision register check and the vector check. Swift type-checks with and without
  `-D MEEDYA_LIVE_ACTIVITY`. The full suite was NOT run (it takes over an hour).
- Stage 4: `test_letterbox` (14), `test_chapter_signals` (35), chapter_summary, suggest and display tests pass. Not checked: the refine phase prints no progress lines; any real film; the Swift side.
- Stage 5: `test_letterbox` (17, 3 new), `test_black_bars_sheet` (5, source-level), guide, build list, resizable sheets, picture bars, properties view, chapter editor/suggest/stream, live activity tests pass; Swift type-checks with and without the Live Activity flag. THE SHEET HAS NOT BEEN SEEN ON SCREEN (app not launched); no click-through, VoiceOver or real film. Row picture sizes and layout unverified.
- Synthetic clips only. NOT checked: any real film, the app on screen (it was not launched), Level 5 inside an MP4 (the clip
  made here had no Dolby Vision record there), joins (they write no sidecar, so nothing is carried), any television or player.

## Next
1. Opus review of stages 1 to 3, then the full suite once.
2. Stage 6 onward (the three writers) as the plan says; each writer can be dropped alone.
3. File the tracker issues the plan names (MeedyaSuite-core notes; keep unconfirmed detections in the analysis block).

## Waiting on the owner
- Nothing new for this branch. Release approval for build 90 and the notary profile are as on `b90-sing`.
