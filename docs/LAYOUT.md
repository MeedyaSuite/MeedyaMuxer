# Repository layout

Set by D-440 (build 89). Plain map of where things live. Earlier decision records, plans and notes name the old flat
`src/<file>` paths and are not rewritten; use this page to find a file's present place.

## The tree

| Folder | What it holds |
|---|---|
| `src/apple/` | Everything that only makes sense on a Mac: all Swift files (the app, and the helper programs `TrashOriginal`, `AppleAudioCopy`, `apple_decode_check`, `image_prepare`, `InstallApp`, plus `pgs_ocr.swift`, which uses Apple Vision), `MeedyaMuxer.entitlements`, the icon pictures (`MeedyaMuxer.svg`, `TMDB-Approved.svg`), `build_app_icon.py` (makes the Mac icon file), `Credits.html` and `build_fdk_ffmpeg.zsh` (builds the Mac FFmpeg with FDK AAC). |
| `src/engine/` | The shared worker that does the real media work: the Python modules (`remux_helper.py` and the rest; `free_space.py` answers every "is there room" question, D-633; `make_room.py` is the opt-in step that makes macOS clear space first, D-634; `truehd_versions.py` reads, decodes and judges the versions stored inside a Dolby TrueHD track, #812), `subtitle_writer/` (the text-subtitle writer package), four C files (`compact_flac.c`, `hdr_measure.c`, `pgs_images.c`, `pgs_states.c`; plain C with no Apple calls), and data files (language lists, the language registry copy, `meedyameta.schema.json`, `ocr_corrections.json`). |
| `tests/` | Unit tests and test helpers. `tests/srclayout.py` says which `src/` folder a file name lives in. |
| `tools/` | Build, check and release scripts. |
| `docs/` | Goals, plans, handoff, building notes and this page, with `decisions/` (the decision register), `plans/` (and `plans/history/`), `notes/`, `specs/`, `ci/` and `issue-screenshots/`. |
| `.github/workflows/` | The automatic checks and the backport workflow (see `docs/security-automation.md`). |
| `third_party/` | Licence notices for bundled third-party code. |
| `build/` | Build output; git ignores it. |

## Apple-only or shared

- Apple-only: everything in `src/apple/`. A Windows, Linux or Android version does not reuse these.
- Shared: everything in `src/engine/`. The Python worker is written to run on any system that has Python, FFmpeg and MKVToolNix. Its C files are plain C. `BuildApp.command` builds `hdr_measure.c`, `pgs_states.c` and `pgs_ocr.swift` into signed programs inside the app, and `pgs_images.c` too only when `MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH` names a static FFmpeg kit; the worker uses a built program first and compiles from source only when there is none (`src/engine/shipped_helpers.py`). `compact_flac.c` is compiled when needed. `pgs_ocr.swift` stays in `src/apple/` because it needs Apple Vision.

## Other platforms

`windows/`, `linux/` and `android/` folders (each beside `apple/`, with their own app code) are created only when work on that platform starts, not before (D-440). They will use `src/engine/` as it is, or the shared code in MeedyaSuite-core where logic has moved there (D-307).

## The built app is unchanged

Inside the built app, the worker is still flat: every worker file, data file and `pgs_ocr.swift` sits directly in `Contents/Resources/`, so the worker finds its modules and data exactly as before. `BuildApp.command` reads Swift from `src/apple/` (`$apple_src`) and worker and data files from `src/engine/` (`$engine_src`) and copies them into the same places in the app as it did before the split.

## Running from the repository

`Launch.command` runs `src/engine/remux_helper.py`. For tests, put `src/engine` and `tests` on `PYTHONPATH`.
