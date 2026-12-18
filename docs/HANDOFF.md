# Handoff (current state only; overwritten, not appended)

## Where the work is
- Branch `b91-crop` (from `b90-sing` at 6d63830) builds issue #618: black-bar and crop hints. Plan:
  `docs/plans/build91-crop-hints.md` (eight stages). Stages 1 to 3 are done and pushed to `origin b91-crop`; the code
  commit for stage 3 is 6b0e9ca. NONE of it is reviewed yet. Stage 4 (detection) has not been started.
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

## Checked and not checked
- Passed: `test_display_section` (22), `test_display_signals` (20), the meedyameta, chapter_summary, properties, picture_bars,
  guide and trim tests, the decision register check and the vector check. Swift type-checks with and without
  `-D MEEDYA_LIVE_ACTIVITY`. The full suite was NOT run (it takes over an hour).
- Synthetic clips only. NOT checked: any real film, the app on screen (it was not launched), Level 5 inside an MP4 (the clip
  made here had no Dolby Vision record there), joins (they write no sidecar, so nothing is carried), any television or player.

## Next
1. Opus review of stages 1 to 3, then the full suite once.
2. Stage 4 onward (detection, review sheet, then the three writers) as the plan says; each writer can be dropped alone.
3. File the tracker issues the plan names (MeedyaSuite-core notes; keep unconfirmed detections in the analysis block).

## Waiting on the owner
- Nothing new for this branch. Release approval for build 90 and the notary profile are as on `b90-sing`.
