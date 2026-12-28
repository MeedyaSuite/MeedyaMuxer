# OCR step 3: the versioned correction table, measured (D-300, D-302)

Measured on 2026-12-09, macOS 27.2.1, `src/apple/pgs_ocr.swift` unchanged, table version 1 (`src/engine/ocr_corrections.json`). The set now has
261 synthetic pictures: the 219 of earlier steps plus 42 NEGATIVE pictures (14 lines that must never change: `J. Smith`,
`Mr J Smith is here`, `S&P 500`, `Q&A`, `AT&T`, `Jack`, `I love you`, `fl oz`, `Thanks, J`, and so on). Same reader, one run each;
"after" runs `score.py --cleanup`, which applies the table to each line Vision returned, exactly as the app does. Each cell is
CER / exact; recall and false notes are shown where defined.

| category | before | after |
|---|---|---|
| plain | 0.1% / 96.5% | 0.0% / 100.0% |
| music | 8.0% / 0.0%, recall 0.0% | 4.2% / 35.4%, recall 74.1% |
| bracket | 0.0% / 100.0% | 0.0% / 100.0% |
| dash | 1.6% / 80.0% | 1.6% / 80.0% |
| ellipsis | 13.7% / 40.0% | 13.7% / 40.0% |
| quote | 7.0% / 0.0% | 7.0% / 0.0% |
| italic | 6.0% / 50.0%, recall 0.0% | 5.1% / 60.0%, recall 80.0% |
| accent | 0.3% / 90.0% | 0.3% / 90.0% |
| negative (new) | 0.0% / 100.0% | 0.0% / 100.0% |
| canvas 720x480 | 2.7% / 67.8% | 2.0% / 75.3% |
| canvas 1920x1080 | 2.6% / 69.0% | 1.9% / 75.9% |
| palette smooth | 2.6% / 68.4% | 2.0% / 75.3% |
| palette 4-colour | 2.6% / 67.8% | 1.9% / 75.9% |
| ALL | 2.6% / 68.2%, recall 0.0% | 2.0% / 75.5%, recall 74.1% |

False-note rate: 0.0% before and after in every category (the 42 negatives and 57 plain pictures: no note was invented).

## Against the D-300 rules

- No category's CER rises: met (it falls in plain, music, italic and every canvas and palette row; the rest are unchanged).
- False-note rate at most 0.5%: met (0.0%; 99 pictures that must hold no note, none got one).
- Music-note recall improves: met (0% to 74.1%). The target of 95% is NOT met, and the first version of the table (85.2%) has
  been deliberately made safer: see "Safety changes" below. Wrong text is worse than a missed note.

## Safety changes after the Opus review (same table version 1, rules changed before release)

The review found three serious faults, each confirmed end to end. The table now runs on the WHOLE cue (all lines together, with the
track language), not line by line:

- Wrapped sound descriptions lost a real letter (`(both looking away /` + `laughing loudly)` became `(aughing loudly)`). The bracket
  rules q-004 to q-007 now fire only when the whole cue has exactly one more stray bracket of that kind, so the repair makes the
  brackets balance; a description wrapped over two lines is already balanced and is left alone. A lower-case description is
  repaired only in a one-line cue.
- Letter lookalikes (`J`, `S`, `s`, `f`, `d`, `r`) were changed in every language (Czech `S tebou` means "with you"). They now change
  only on an English track; unknown or `und` means symbols only.
- Letters also hit ordinary English (`J Smith went home`, `Agent J`, `the letter r`). They now change only when the cue shows other
  signs of a song: a real note already in the cue, a bullet or inverted question mark at a line edge, a line that is only a
  symbol, or a lookalike at BOTH ends of one line (`J Hello there J`). `&` needs the same signs (so `Procter &` and `& Jerry are here`
  stay), unless it is alone on its line. `•` and `¿` stay as before. A lone `J` line needs English and the same signs.

Cost: recall fell from 85.2% to 74.1%. A song line such as `J Happy birthday to you` on its own is now left for the person to fix.

## What the table does (version 1)

q-001 note at line start (`•`, `¿`; `&`; also `J`, `S`, `s` when the line has 3 or more words; letters and `&` only with the song signs above, letters only on English tracks), q-002 note at line end (same, plus
`f`, `d`, `r`; not after a comma, colon or dash), q-003 a line that is one such symbol, q-004 to q-007 a bracket read as `I`, `l`
or `|` in a sound description (square and round, opening and closing), q-008 a lone `|` before a lower-case word becomes `I`.
No rule touches the inside of a word. No style rules (curly quotes, the ellipsis): left for a future setting. Every token in
q-001 to q-003 was one Vision actually produced in the 48 music pictures (`&`, `J`, `s`, `S`, `•`, `¿`, plus `f`, `d`, `r` once each at the end).
No rule was dropped: none raised CER anywhere.

## Why recall stops at 74.1%

- When Vision drops the note altogether (for example `Way up high ♫` read as `Way up high`, or a lone `♪` read as nothing),
  no text is left for a rule to fix. That is for step 4 (a symbol matcher on the picture itself).
- The table always writes the single note `♪`. Where the picture had `♫` the CER is the same as before (one character wrong),
  and the scorer counts both characters as notes.

## Limits

- Synthetic clean pictures from system fonts, English text, one run. The rules were written from the very same set they were
  measured on, so the gain is probably larger here than on real discs; real discs may also produce other lookalikes. The owner's
  discs have not been measured; `score.py --folder DIR --cleanup` does that.
- The 42 negatives are the original ones; the reviewer's cases (`J Smith went home`, `Agent J`, `Procter &`, the wrapped brackets, Czech `S tebou`) are pinned in tests/test_ocr_corrections.py, not in the picture set.
- Two-word lines such as `Hello J` or `J Happy` are not fixed on purpose (they look like a name); lines of 3 words or more are.
- `1` read for `I` (seen once: `1 suppose so`) is not fixed: a digit before a word is too often real.
- A false-note rate of 0.0% on 99 pictures only shows it is below about 3% with confidence; the 0.5% target needs the real discs.
