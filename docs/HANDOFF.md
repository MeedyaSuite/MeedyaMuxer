# Handoff (current state only; overwritten, not appended)

## Where the work is
- Branch `b91-crop` (from `b90-sing`) builds issue #618 (black-bar and crop hints, plan `docs/plans/build91-crop-hints.md`). Stages 1 to 8 are built
  and pushed; decisions D-462 to D-471. Build 90 (`b90-sing`) is unpublished and waits for the owner (D-444, D-453).
- The Settings (Pictures, all off by default): copy picture-area signals into `.meedyameta`; **Hide the black bars for the whole film** (D-465,
  `display_write.py`); **Add Dolby Vision picture-area data (Level 5)** (D-466, `dv_level5.py`); **Add picture-shape flags (AFD)** (D-467, `afd.py`).
  The sheet **Black Bars in This Video** (`BlackBarsInVideoSheet.swift`) saves confirmed stretches.
- Issue #620 (smaller review findings) was worked through on this branch; each item is fixed, judged not a defect, or left with a reason in the
  last fix report. Fixed: false "Bars were not hidden" line on replace jobs; `Plan.finish` catches more errors; sampled AFD reads pair codes with
  times from one ffmpeg seek; Level 5 "all" report; notes carried under mode `needed`; read-backs find the video by its number in the new file;
  AFD-only video keeps container HDR10; Level 5 keeps the track title; sheet sentence in stored pixels; sheet cannot be dismissed mid-save;
  turned files refused before the pass; wording of the passes/timeout; MKV to MKV of MakeMKV rips (tag language, hvcC reserved bit, names the
  copy adds). Not yet re-reviewed.

## Next
- Opus re-check of the #620 fixes only. Then the owner decides about build 91.
- Decided and built (D-472): the Matroska "minimum cache" track setting is dropped without asking and named in the Run Log, whatever its value
  (`COSMETIC_TRACK`, `quiet_drops` in `matroska_keep.py`; used by `verify_matroska_details`). Not yet reviewed. Other unwritable settings still stop a job.

## Checked and not checked
- Passed after the fixes: test_display_write, test_dv_level5, test_afd, test_display_section, test_display_signals, test_letterbox, test_black_bars_sheet,
  test_matroska_keep (now with the minimum-cache tests), test_loss_items, test_lesser_findings, test_hdr_metadata, guide and build-list checks, decision check; Swift type-checks both ways.
- NOT done: no screen check of the sheet or Settings; no whole replace-the-original job; no real broadcast, player or television; no job that drops
  a video track; full suite not run.
