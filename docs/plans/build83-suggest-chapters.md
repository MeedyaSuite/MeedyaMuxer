# Build 83: the Suggest Chapters screen (#294) and the Credits section (#531)

**Closed:** published in build 83; simple view added in build 84 (`1d80d70a`). Nobody has clicked through it.

Plan of 11 December 2026 (Opus), under D-338 and D-339. Terminal line to add when it lands.

**Already built:** worker commands `--chapter-analyse` (`chapter_signals.analyse_job`) and `--chapter-suggest` (`chapter_suggest.suggest_job`, also `action:"add"`), in `run_chapter_command` and `CHAPTER_COMMANDS` in `src/engine/remux_helper.py`; `ChapterWorker.stream` in `src/apple/ChapterEditor.swift` and `src/apple/ChapterWorkerStream.swift`; progress, Stop, partial results, 60 s stall limit, cache. **Missing:** the sheet, settings, ways in.

## What the owner sees
- "Suggest Chapters…" in four places: menu-bar Chapters menu, editor Edit menu and right-click menu (`ChapterMenuContent`), a toolbar button beside "Add Chapter at Player Position", and the empty-list sentence. Only when the list is loaded, not locked or busy, and the file has pictures or sound.
- A resizable sheet (D-136, `ResizableSheet`, like `EditionFilterSheet`): settings left, list right, Cancel and Add below. Analysis starts on opening, whole file, bar + step in words + Stop. Stop keeps a partial list with the worker's note and offers Analyse Again. Cached files answer at once. Mac kept awake (D-148). A sound-track picker only when more than one (`summary.soundTracks`).
- Rows: tick box, time (`ChapterClock.shown`, D-278), editable name, reasons, confidence word, VoiceOver labels. "Already a chapter" rows start unticked. Header counts, worker notes, Select All/None. Selecting a row in a picture file previews that exact picture (`--chapter-picture`), in a sheet-only folder deleted on close, never attached to chapters.
- Settings (D-268 defaults = `DEFAULTS` in `chapter_suggest.py`): sources Scene/Black/Silence, optional every N minutes or N equal parts; sensitivity 0.40; gaps 120 s and 30 s; silence below -50 dB for 2.0 s; black 0.3 s at 98%; lead-in 0.25 s; optional "About N chapters"; "Show weaker suggestions" off; name pattern "Chapter {n}". Each change re-runs `--chapter-suggest` after 300 ms; newer cancels older (`EditionFilterSheet` generation pattern). Ticks and names kept for rows with unchanged time. Settings remembered; Reset to Defaults in the sheet and in Settings.
- Target (D-266): selected plain set (default), a new set, or sub-chapters inside the selected chapter (limits range). Keep by default; Replace says "Replace removes N chapters". Ordered set shows `ORDERED_REFUSAL`, linked set the D-119 reason; neither selectable. MP4/MOV: new set / sub-chapters show the D-269 sentence and offer the main list.
- "Add N Chapters" is one Undo step "Add N Suggested Chapters" (D-265). Cancel/Escape stops analysis and changes nothing (D-264). Nothing reaches the file until Save.

## Worker changes (small)
- Add `frame` (picture number, index in `signals.times`; None for sound-only) to each `suggest()` row; test it matches `grab_frame` numbering.
- Add `action:"clear"` to `suggest_job`: `{"action":"clear","cache":folder}` -> `{"removed": n}` via `chapter_signals.clear_cache`.
- Keep-mode overlap: an existing chapter's explicit end may overlap a new chapter. Run `--check-chapters` on that case and report whether it is a warning or a blocking error. If it blocks Save, STOP and report; do not invent a rule.
- Job shapes: analyse `{source, cache, soundTrack?, threads?, stallSeconds?}`; suggest `{cache, key, settings, existing:[ns]}`; add `{action:"add", document, edition, rows:[{ns,name}], mode, language, parentPath, endNs}`. "New set": app appends an empty plain edition to a copy and sends the copy.

## Swift
- New `src/apple/SuggestChaptersSheet.swift`: job/reply Codable types, `SuggestSettings` (UserDefaults), `SuggestChaptersModel`, the sheet view, `ChapterSession.addSuggestedChapters(_:count:)` through one `change(...)` call like `addGeneratedEdition`. No `URLSession`/`NWConnection`/`Network` (D-272).
- `src/apple/ChapterEditor.swift`: `@Published var suggest: SuggestOpening?`, `.sheet(item:)`, menu items, `ChapterMenuActions` fields, empty-list sentence.
- `ChapterSettings` in `src/apple/MacRemuxHelperApp.swift`: "Suggest Chapters" group, Advanced disclosure (flash distance), "Clear Analysis Cache".
- Add the file to the swiftc line of `BuildApp.command`, and to every test list that names `EditionFilterSheet.swift` (`test_chapter_editor_contract.NEW_FILES`, `test_chapter_editor_session.FILES`, `test_language_field`, `test_player_layout`, `test_build_module_list`, others found by grep) and `SWIFT_FILES` in `test_chapter_suggest_local_only.py`.

## Credits (D-339, #531)
Credits page in `src/apple/CatalogSettings.swift`: a "Bundled tools" section (MKVToolNix, MediaInfo, IAMF decoder, HDR tools, Auro-3D detection; licence and notices folder each), plus a marked FDK AAC line shown only when the encoder file (`ffmpeg-fdk`) is really in the app. Standard build never shows it.

## Tests
Extend `tests/test_chapter_suggest_commands.py` (frame, clear, overlap); new `tests/test_suggest_chapters_sheet.py` (text checks like `test_edition_filter_sheet.py`: defaults equal `DEFAULTS`, weaker hidden, Keep default, Undo name, one `change`, Cancel stops worker, menu entries); `tests/chapter_editor_check.swift` contract cases; session test that one Undo removes all added chapters; Credits text test. Full suite (`python3 -m unittest discover -s tests -q`, HOME/TMPDIR in scratch), guide tests, `check_decisions_recorded.py`. Python is 3.9.6.

## Risks
Each slider change starts Python and loads the store (~26 MB for 2 h): measure on a synthetic 2 h store; if over 2 s lengthen the pause and report. Preview numbering. Keep-mode overlap. Out: speech titles, cloud titling, queue/batch (#431), #426 to #430, #432.

## Packages (Sonnet Medium builders; Opus reviews)
- **P1** worker: frame, clear, overlap check + tests. Accept: `test_chapter_suggest*`, `test_chapter_signals`, `test_chapter_suggest_local_only` pass.
- **P2** Swift model and plumbing: new file, settings, model, `addSuggestedChapters`, build line, test lists, contract/session tests; measure speed. Accept: app typechecks, those tests pass.
- **P3** Swift UI: sheet view, four ways in, Settings group, Credits section (#531), sheet-text tests. Accept: typecheck, tests pass.
- **P4** (Haiku): USER_GUIDE `### Suggesting chapters` under Chapter editor (only `###` headings, paragraphs, single-level lists), Credits mention, handoff, issue updates; then full suite, Opus review, build under D-338.

## Owner's manual check list (nobody has clicked the screen yet)
1. On a film MKV, open the sheet from each of the four places. 2. Watch the bar, press Stop, check the partial note. 3. Move sensitivity and gaps; the list updates. 4. Untick rows, rename one, Add, Undo once, Redo. 5. Cancel mid-analysis: nothing changes. 6. Use Replace and check the count. 7. Try an ordered set and a linked set (refused). 8. Try sub-chapters inside a chapter. 9. On an MP4 try a new set (one-list note). 10. Use a sound-only M4A/MP3 (silence only). 11. Open the same file again: instant (cached). 12. Clear the cache in Settings. 13. Save and check the read-back and loss list. 14. Check Run Log and status show no file names beyond what exists today. 15. Credits page shows Bundled tools; a Plus build also shows the FDK line.
