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
(D-300 step 3) exists. The importer that proposes rules is a later step.

Test it with `python3 -m unittest tests.test_ocr_learn`.
