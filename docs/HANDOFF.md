# Handoff (current state only; overwritten, not appended)

## Where the work is
- Branch `b91-crop` (from `b90-sing`) builds issue #618 (black-bar and crop hints, plan `docs/plans/build91-crop-hints.md`). Stages 1 to 8 are built
  and pushed; decisions D-462 to D-468. Build 90 (`b90-sing`) is unpublished and waits for the owner (D-444, D-453).
- The Settings (Pictures, all off by default): copy picture-area signals into `.meedyameta`; **Hide the black bars for the whole film** (D-465,
  `display_write.py`); **Add Dolby Vision picture-area data (Level 5)** (D-466, `dv_level5.py`); **Add picture-shape flags (AFD)** (D-467, `afd.py`).
  The sheet **Black Bars in This Video** (`BlackBarsInVideoSheet.swift`) saves confirmed stretches.
- Opus review of stages 5 to 8: the serious findings are fixed on this branch (fix pass, not yet re-reviewed):
  1. `write_mp4_crop` no longer holds the media data in memory (1 MiB-block SHA-256 of the bytes before the movie box; test with a 50 MB block, peak < 8 MB).
  2. The Level 5 Setting never stops a job: `drop_level5_that_cannot_run` (remux_helper.py) checks free space and `validate_ops` for Level-5-only requests and drops them with a Run Log line.
  3. A job that replaces the original skips all three Settings (`REPLACES_ORIGINAL_NOTE`; queue row says "not added: ... only made on a new copy").
  4. D-471 corrects D-469 (DSF/DFF are covered by D-226 once built; D-469 carries a back-pointer).
  5. Sheet's **Keep as It Is** is disabled while saving; the queue row names the real video track (`track` in the inspection).

## Next
- Opus re-check of the fixes only. Then the owner decides about build 91.

## Checked and not checked
- Passed: test_display_write (18), test_dv_level5 (19), test_afd (15), display_section, display_signals, letterbox, black_bars_sheet, hdr_metadata, dv81_*, guide, build list, decision check; Swift type-checks both ways.
- NOT done: the three Settings and the sheet have not been seen on screen; the replace-the-original skip is tested from the source text and the helper, not by running a whole replace job; no real film other than the memory measure in the fix report; full suite not run.
