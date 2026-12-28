# OCR measuring tools (D-300, step 1)

These tools measure how well the app's picture-subtitle reader (`src/apple/pgs_ocr.swift`, which uses Apple Vision) reads text.
They change nothing in the app. They need a Mac with Xcode command line tools. No pictures or fonts are ever committed.

## Step 1: make the synthetic set

    python3 tools/ocr_eval/make_set.py /tmp/ocr-set

This draws about 220 subtitle pictures (light text, dark outline, transparent background) with fonts already on the Mac
(Arial, Verdana, Helvetica Neue, Trebuchet MS), at about 28 px (720x480 canvas) and 50 px (1920x1080 canvas), some as a
four-colour DVD-style picture. It also writes `expected.json`, the text each picture should read as. Delete the folder after use.

## Step 2: score it

    python3 tools/ocr_eval/score.py /tmp/ocr-set --report report.json

It compiles `pgs_ocr.swift` the same way the app does, runs it, joins the lines of each picture top to bottom, and prints
one row per category. Add `--detail` to put expected and read text per picture in the report (synthetic sets only).

## Your own disc pictures

    python3 tools/ocr_eval/score.py --folder ~/Desktop/disc-pictures

The folder holds your PNGs and an `expected.json` mapping each file name to the correct text, for example
`{"0001.png": {"text": "♪ Hello ♪", "tags": ["music"]}}` (a plain string also works). Pictures stay where they are and are
never copied. The report holds scores only, no text. Keep the folder out of the repository and delete it afterwards.

## Trying a variant of the reader (D-300 step 2)

    python3 tools/ocr_eval/score.py /tmp/ocr-set --languages en-US          # pass a language list to the reader
    PGS_OCR_PREP="margin=0.15,solid" python3 tools/ocr_eval/score.py /tmp/ocr-set   # prepare pictures before reading

`--source file.swift` measures another copy of the reader. Results of step 2 are in `STEP2.md`.

## Measuring the correction table (D-300 step 3)

    python3 tools/ocr_eval/score.py /tmp/ocr-set --cleanup     # apply src/engine/ocr_corrections.json to each line, as the app does

Run it with and without `--cleanup` and compare. The set includes a `negative` category of real text that must never change.
Results are in `STEP3.md`.

## The music-note matcher (D-300 step 4)

It is part of `src/apple/pgs_ocr.swift` and on by default; `MEEDYA_OCR_CLEANUP=0 python3 tools/ocr_eval/score.py SET --cleanup` measures the step 3 state without it. Results and limits are in `STEP4.md`; `make_note_templates.swift` rebuilds the templates from open-licence font files.

## What the numbers mean

- **CER** (character error rate): the number of single-character fixes (insert, delete, change) needed to turn what was read
  into what was expected, divided by the expected length. Lower is better; 0% is perfect.
- **exact**: share of pictures read exactly right.
- **note recall**: of the music notes (♪ ♫) that should be there, the share that were read. Higher is better; target 95%.
- **false notes**: of the pictures that should have no note, the share where a note appeared anyway. Lower is better; target 0.5%.
- A dash means the number does not apply to that category (for example, no notes were expected).
- Spacing, line breaks and accent spelling (e plus accent versus the single letter) are ignored; punctuation style
  (curly versus straight quotes, "…" versus "...") is NOT, so those count as errors.

## Limits

The synthetic pictures are clean computer-drawn text. Real discs add scaling blur, compression noise and unusual fonts, so
treat synthetic numbers as a floor for comparing changes, not as the real-world score. Use `--folder` on real pictures too.
Fast unit tests of the scoring functions are in `tests/test_ocr_eval.py`.
