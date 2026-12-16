# OCR step 4: the music-note matcher, measured (D-300, D-391)

Measured on 2026-12-13, macOS 27.2.1, `src/apple/pgs_ocr.swift` with the matcher. "Before" is the step 3 state: the same reader with the
matcher switched off (`MEEDYA_OCR_CLEANUP=0`) and then the correction table applied (`score.py --cleanup`). "After" is the matcher
on (the default) and then the table. One run each; Vision may vary slightly between runs.

## What the matcher does

It looks at the picture itself, not at Vision's text. Every mostly opaque pixel (fill and outline together) is joined into shapes.
A shape of note proportions that has a clear gap beside it, at the start or end of a row of text, is squeezed into 16 by 16 cells and
compared with templates of the music-note glyphs of five open-licence fonts (DejaVu Sans, DejaVu Sans Mono, Noto Music, Liberation
Sans, Liberation Mono; licences in `third_party/ocr-note-glyphs/`). A match at 0.70 or better (correlation, against the template
thickened like an outline) counts as a note. The note then replaces a one-character lookalike Vision read in its place, or is added
when Vision dropped it, or becomes a line of its own when Vision read nothing on that row. Vision's text is kept in `vision_text`
and the step in `matcher` (`note_start`, `note_end`, `note_alone`) in the review file. The same setting (`MEEDYA_OCR_CLEANUP`)
switches it off.

## Set 1: the repository's own set (261 pictures, Arial, Verdana, Helvetica Neue, Trebuchet MS)

| category | before: CER / exact, note recall | after: CER / exact, note recall |
|---|---|---|
| plain | 0.0% / 100.0% | 0.0% / 100.0% |
| music | 4.2% / 35.4%, recall 74.1% | 2.0% / 75.0%, recall 96.3% |
| bracket, dash, ellipsis, quote, accent, negative | unchanged | unchanged |
| italic | 5.1% / 60.0%, recall 80.0% | 4.6% / 70.0%, recall 100.0% |
| canvas 720x480 | 2.0% / 75.3%, recall 72.2% | 1.7% / 82.8%, recall 96.3% |
| canvas 1920x1080 | 1.9% / 75.9%, recall 77.8% | 1.6% / 82.8%, recall 96.3% |
| palette smooth | 2.0% / 75.3%, recall 74.1% | 1.7% / 82.8%, recall 96.3% |
| palette 4-colour | 1.9% / 75.9%, recall 74.1% | 1.7% / 82.8%, recall 96.3% |
| ALL | 2.0% / 75.5%, recall 74.1%, false notes 0.0% | 1.7% / 82.8%, recall 96.3%, false notes 0.0% |

Per symbol (notes expected, found as any note, found as that exact symbol):

| symbol | expected | before: any / exact | after: any / exact |
|---|---|---|---|
| ♪ | 54 | 40 (74.1%) / 40 | 54 (100.0%) / 54 |
| ♫ | 27 | 20 (74.1%) / 0 | 24 (88.9%) / 6 |

Precision: 213 pictures hold no note; none got one, before or after (false-note rate 0.0%).

## Set 2: a held-out set with different fonts (made with a scratch copy of `make_set.py`, not committed)

Times New Roman, Georgia, Tahoma, Courier New, Gill Sans; same 261 lines, sizes and palettes. The templates and the threshold
were NOT tuned on it; it checks that the matcher is not just fitted to Set 1.

| | before | after |
|---|---|---|
| music: CER / exact, recall | 5.9% / 27.1%, 49.4% | 2.6% / 62.5%, 86.4% |
| italic recall | 40.0% | 60.0% |
| ALL: CER / exact, recall | 2.4% / 72.8%, 49.4% | 1.9% / 79.3%, 86.4% |
| false notes (ALL) | 0.0% | 0.0% |
| ♪ any / exact (54) | 26 / 26 | 50 (92.6%) / 50 |
| ♫ any / exact (27) | 14 / 0 | 20 (74.1%) / 6 |

## Against the D-300 rules

- Character error rate does not rise in any category on Set 1 (it falls in music, italic and every canvas and palette row) or in
  any on Set 2: met.
- False-note rate at most 0.5%: met on both sets (0.0%; 213 pictures with no note on each).
- Music-note recall at least 95%: met on Set 1 (96.3%); NOT met on the held-out Set 2 (86.4%). Set 1 is the set the repository
  tracks; Set 2 says the real-world figure is lower.

## Why the threshold is 0.70

On Set 1 the best shape that is not a note scored 0.64 and every note found scored 0.66 or more. Raising the bar to 0.70 loses no note
on either set and leaves a margin; 0.55 reached 100% recall on Set 1 but invented notes (1.9% false), so it was rejected.
Wrong text is worse than a missed note.

## Limits

- What is still missed: the beamed pair ♫ in Arial, Times New Roman and Georgia (their ♫ has big round heads and a sloped beam
  unlike any open-licence template; found as a note only when Vision or the table already helps), a lone ♪ in Courier New (its stem is
  too thin once the outline is added), and a lone ♫ in any font. Where the matcher is unsure it does nothing.
- ♪ and ♫ are told apart only roughly: on Set 1 only 6 of 27 ♫ come out as ♫, the rest as ♪ (the same one-character error the table
  already made). Recall counts both as notes.
- Synthetic, clean, outlined pictures; the thresholds were chosen on them. Real discs add blur and compression noise and other
  fonts, and the matcher only sees shapes with an outline or a clear background: a subtitle on a solid box is one big shape and is
  left alone (the matcher does nothing, it does not guess). Karaoke or one-letter-high text could look like a note.
  The owner's discs have not been measured (`score.py --folder DIR --cleanup` does that).
- A note found inside a line (not at the start or end) is ignored on purpose.
- The templates are fixed in the source. Rebuild them with `tools/ocr_eval/make_note_templates.swift` (usage in its header).
- Step 5 (a small trained symbol model) is NOT started: Set 1 meets the target, the held-out set does not. Decision for the owner in D-391.
