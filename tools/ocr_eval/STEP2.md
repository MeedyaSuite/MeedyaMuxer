# OCR step 2: picture preparation, measured (D-300)

Measured on 2026-12-09, macOS 27.2.1 (build 26B131), set of 219 synthetic pictures from `make_set.py` (same set and scorer as
`BASELINE.md`), one run each. Each change was tried alone on top of the baseline reader. Rule from D-300: keep a change only if
CER does not rise in ANY category and overall CER or exact-line rate improves. Each cell is CER / exact.

| category | baseline | margin 15% (min 16 px) | solid background | plain black on white | enlarge 2x under 60 px | enlarge 3x under 60 px |
|---|---|---|---|---|---|---|
| plain | 0.1% / 96.5% | 0.2% / 91.2% | 0.1% / 96.5% | 0.0% / 98.2% | 0.0% / 98.2% | 0.1% / 96.5% |
| music | 8.0% / 0.0% | 10.4% / 0.0% | 10.3% / 0.0% | 8.7% / 0.0% | 8.4% / 0.0% | 9.7% / 0.0% |
| bracket | 0.0% / 100.0% | 0.2% / 97.2% | 0.0% / 100.0% | 0.3% / 94.4% | 0.0% / 100.0% | 0.0% / 100.0% |
| dash | 1.6% / 80.0% | 1.6% / 80.0% | 2.6% / 60.0% | 2.1% / 73.3% | 1.6% / 80.0% | 1.6% / 80.0% |
| ellipsis | 13.7% / 40.0% | 13.7% / 40.0% | 14.0% / 40.0% | 14.0% / 40.0% | 13.4% / 40.0% | 13.4% / 40.0% |
| quote | 7.0% / 0.0% | 6.7% / 0.0% | 8.0% / 0.0% | 8.0% / 0.0% | 6.7% / 0.0% | 6.7% / 0.0% |
| italic | 6.0% / 50.0% | 6.1% / 50.0% | 6.4% / 50.0% | 6.4% / 50.0% | 5.8% / 50.0% | 5.8% / 50.0% |
| accent | 0.3% / 90.0% | 0.4% / 86.7% | 1.1% / 83.3% | 1.0% / 86.7% | 0.3% / 90.0% | 0.3% / 90.0% |
| canvas 720x480 | 3.0% / 61.6% | 3.6% / 59.6% | 3.4% / 59.6% | 3.3% / 60.3% | 3.0% / 62.3% | 3.4% / 61.6% |
| canvas 1920x1080 | 2.9% / 63.0% | 3.1% / 60.3% | 4.1% / 60.3% | 3.4% / 61.6% | 2.9% / 63.0% | 2.9% / 63.0% |
| palette smooth | 3.0% / 62.3% | 3.1% / 60.3% | 3.6% / 59.6% | 3.2% / 60.3% | 2.9% / 63.0% | 2.9% / 62.3% |
| palette 4-colour | 2.9% / 61.6% | 4.2% / 58.9% | 3.8% / 60.3% | 3.6% / 61.6% | 3.1% / 61.6% | 3.9% / 61.6% |
| ALL | 3.0% / 62.1% | 3.4% / 59.8% | 3.7% / 59.8% | 3.4% / 60.7% | 3.0% / 62.6% | 3.2% / 62.1% |

Other runs: margin 15% plus solid background 3.9% / 57.5% (worse). Enlarging 2x under 100 px: 3.1% / 61.6% (accent rises to
0.7%). Enlarging 1.5x under 100 px: 2.9% / 61.6% (italic rises to 6.3%, exact falls).

## Outcome

- **Margin, solid background, plain black on white, enlarging: none kept.** Each raised CER in at least one category on this set.
  The closest, enlarging 2x under 60 px, raised overall exact from 62.1% to 62.6% and plain to 0.0% but music CER rose from 8.0%
  to 8.4% (one character in a few pictures). It fails the "no category rises" rule, so it is not on. Plain black on white made
  Vision read a few music notes (note recall 2.5% on the 720x480 canvas), but CER still rose.
- The code for all four is still in `src/apple/pgs_ocr.swift`, OFF by default, behind the `PGS_OCR_PREP` environment variable (for
  example `PGS_OCR_PREP="margin=0.15,solid,scale=2:60"`). The app never sets it. It exists so the owner's real discs can be
  measured the same way, because clean synthetic text may not behave like real disc pictures. Boxes are mapped back onto the
  original picture (`boxInOriginal`) and tested in `tests/test_ocr_step2.py`.
- **Language passing: kept.** `pgs_ocr` takes an optional second argument (for example `en-US`); the app passes it when the
  track's language is known and covered (`vision_language` in `src/engine/remux_helper.py`). Codes this Mac's Vision does not support
  are dropped; with none left, automatic detection is used as before. On the synthetic set (all English) the result with
  `--languages en-US` is identical to the baseline (3.0% / 62.1%), so it costs nothing here; its benefit (stopping Vision
  guessing the wrong language on short lines) is for real discs and is not yet measured.
- **Alternatives: kept.** Each line now also carries `alternatives` (up to two further readings, best first); `text` is still
  Vision's first choice, so existing consumers are unchanged and the measured numbers are identical to the baseline. On this set
  no alternative contained a music note in any of the 48 music pictures (468 alternatives in total), so Vision's other readings
  do not rescue the notes; step 3 and 4 still have to.

## Limits

Synthetic, clean, English-only text, one run each (Vision may vary slightly). The owner's real discs have not been measured.
Differences of about 0.3% in a small category are a few characters. Re-measure with `PGS_OCR_PREP` and `score.py --folder`.
