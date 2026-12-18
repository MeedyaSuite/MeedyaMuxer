# Handoff (current state only; overwritten, not appended)

## Where the work is
- Branch `b91-fix` (from `b91-crop` 38b6073) holds three fixes to black-bar detection (#618) after the Opus review. It is meant to be merged into
  `b91-crop` (another builder works there on stage 6, so `docs/HANDOFF.md` and `docs/decisions/README.md` will need a hand merge; this file is
  only this branch's note). NONE of it is reviewed.
- Fix 1 (D-468, `src/engine/letterbox.py`): above/below and left/right are followed separately; dark pictures (50% black or more) may read wider
  bars, never narrower; side bars only when every picture reads the same, equal sides, and never from dark pictures; neighbouring stretches with the
  same crop merge; the full-size check uses the brightest picture of each third; `confidence` counts only pictures that show the bars.
- Fix 2 (`src/engine/chapter_signals.py`): the picture pass deletes the five unused cropdetect keys (about 184 bytes a picture, was about 303), and the
  picture text cap is `MAX_FRAMES * 256` (`PICTURE_TEXT_CAP`), so the picture count is always reached first.
- Fix 3 (`chapter_pictures._grab_at`, `letterbox.find_black_bars_job`): a grab that lands on the wrong picture is retried once from 10 s earlier (this
  makes MPEG-TS work); a stretch whose full-size picture still cannot be taken is skipped with a note ("The stretch from … was skipped: …"); if every
  stretch fails the job says so in words about black bars; the Dolby Vision profile 5 refusal also says black bars.

## Checked and not checked
- Passed: `test_letterbox` (24), `test_chapter_signals` (36), `test_chapter_summary`, `test_chapter_suggest`, `test_chapter_suggest_commands`,
  `test_chapter_pictures_grab` (17; one test rewritten), hardening, kept, formats, outputs, `test_display_section`, `test_display_signals`,
  `test_black_bars_sheet`, `test_build_module_list`, `test_guide_coverage`, `test_user_guide`, the decision check. No full suite, no app launch.
- Real film (Wicked t78, 261 s): before 12 stretches (about 30 s uncovered, one cutting real picture on the sides); after ONE stretch 1.0 to 260.9 s,
  crop top 138 bottom 138, no sides, confidence 92. Job time 35 s before, 22 s after (first run, includes the picture pass).
- Not checked: a real MPEG-TS film, a real film with a true pillarbox in dark scenes, the sheet on screen.
