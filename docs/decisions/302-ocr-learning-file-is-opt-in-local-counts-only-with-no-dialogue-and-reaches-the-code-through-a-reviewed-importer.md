# D-302 · The OCR learning file is opt-in, local, counts only with no dialogue, and reaches the code only through a reviewed importer

**Date:** 2026-12-09
**Status:** in force

**Question:** Can our own version of the app save a "special file" that records what the picture-subtitle reading (OCR) got wrong and what a person corrected, so it can be imported into the code for future releases, and how do the improvement steps work now and later? The owner asked this after D-300.
**Answer:** Yes. A learning file (`*.ocrlearn`, JSON, schema 1) records only short character mix-ups (at most 3 characters each side) with counts, the situation (start of line, end of line, between letters, next to a bracket, and so on), language, source type, picture height band, table version, app build and date. It never records whole lines, words of 4 or more letters, cue times, file names, paths, film titles or any picture; glyph crops are not recorded. It is made first by an offline tool (`tools/ocr_learn/collect.py`, comparing an OCR review file with the person's corrected SRT); an in-app hook behind a setting that is off by default may follow. Nothing is ever uploaded; the owner copies a file into the repository only if they choose, and committed files hold no dialogue. An importer (`tools/ocr_learn/import.py`) merges files and proposes a rule only when the pair was seen at least 20 times in at least 5 tracks, the token was kept unchanged at most 2% of the time and no competing replacement exceeds 10%; style-only differences (curly or straight quotes, the ellipsis) become a setting, not a correction. A rule enters the shipped, versioned table (`src/ocr_corrections.json`, rule IDs never reused, rules retired not deleted) only if the `tools/ocr_eval` scorer shows no category getting worse and an Opus review finds no serious problem. Applied from the principles (preferences become settings with a safe default; nothing leaves the Mac unless the owner chooses): the tool comes first, then a hidden in-app setting off by default; no separate internal build of the app is made.
**Rules out:** automatic upload; recording dialogue or pictures; a second internal build with its own app identity and notarisation; a rule entering the table from one person's habits without the thresholds and the scorer gate.
**Where:** issue #11, `tools/ocr_learn/` (new), `tools/ocr_eval/`, `src/ocr_corrections.json` (step 3).
**Supersedes:** none.
**Refines:** D-300.

**Issue:** [#11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11)
