# OCR learning file (D-302, step 1)

When the app reads picture subtitles (Blu-ray, DVD, digital TV), it sometimes gets a character wrong, for example a music
note read as "&". If you correct the draft subtitles, your corrections show what it got wrong. This tool turns that into a
small counts-only file, so mix-ups seen many times can later be fixed in a future release.

## Use

    python3 tools/ocr_learn/collect.py Movie.ocr-review.json Movie.reviewed.srt --language en --source pgs

It takes the review file the app wrote and your corrected SRT. It writes `Movie.ocrlearn` next to the review file (or the
file named with `--out`). If that file exists, the new counts are added to it. A file in another format or version is refused
and left alone. Nothing is uploaded; you decide whether to copy a file anywhere.

## What it does

- It pairs each review cue with your corrected cue by the timing line. A cue you retimed is skipped.
- It removes style tags, then lines the two texts up character by character.
- A cue where more than 40% changed is skipped as a rewrite, not an OCR mistake.
- It keeps only short mix-ups (at most 3 characters each side, never a whole three-letter word), with where they sat
  (start of line, end of line, between letters, next to a space, bracket or digit, or other), plus counts of symbols and
  look-alike letters that were left alone.

## What it never records

Whole lines, words of 4 or more letters, times, file names, paths, titles or pictures. A built-in check fails the run if any
text value in the output is longer than 3 characters (apart from the fixed labels, app version, date and language).

## Limits

Only single-character "left alone" counts are recorded, not longer ones. The `table_version` is 0 until the correction table
(D-300 step 3) exists. The importer (below) only proposes rules.

Test it with `python3 -m unittest tests.test_ocr_learn`.

## The importer (D-302, `import.py`)

    python3 tools/ocr_learn/import.py A.ocrlearn B.ocrlearn --out report.md --json report.json

It reads one or many learning files and adds their counts together per language, source, mix-up and situation. A file that is
not format `meedya-ocrlearn` schema 1, or that fails the privacy check, is refused and named in the report; the others are still
used. It **proposes** a rule only when all of these hold: seen at least 20 times in at least 5 tracks; the token was left
unchanged at most 2% of its occurrences in that situation; no other replacement for it takes more than 10%. A rival above 10% makes
a **conflict** (for the step 4 symbol-matcher list). A token left unchanged more than 2% of the time is listed as blocked.
Curly versus straight quotes and the ellipsis go in a separate **style** list. A pair the shipped table already fixes is reported as
"already covered by q-00X" (tested by running `src/engine/ocr_corrections.py` on a made-up line). The report ends every time with: a
proposal is NOT a rule; it needs test pictures, `tools/ocr_eval/score.py --cleanup` with no category's CER rising and false notes
at or below 0.5%, and an Opus review. The importer never edits `src/engine/ocr_corrections.json`.

### Optional gate

    python3 tools/ocr_learn/import.py --gate candidate_table.json --eval-folder DIR [--readings saved.json]

Scores the shipped table and the candidate on the same pictures (using the `tools/ocr_eval` scorer in-process) and refuses (exit 2)
if any category's CER rises or the false-note rate is above 0.5%. It needs Vision, so a Mac, unless `--readings` gives a saved
Vision output (`{picture name: {"lines": [{"text", "y", "h"}]}}`), which is how the tests run it. Passing the gate does not replace
the Opus review.

Limits: thresholds count tracks as summed across files, so give each track to the importer once; "covered" is tested with a
synthetic line per situation, so an unusual rule could be missed; the gate measures only the pictures in the folder.
