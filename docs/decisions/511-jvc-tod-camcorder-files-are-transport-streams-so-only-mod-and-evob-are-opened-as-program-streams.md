# D-511 · JVC .TOD camcorder files are transport streams, so only .MOD and .EVOB are opened as program streams

**Date:** 2026-12-22
**Status:** in force

**Question:** D-510 told FFmpeg that camcorder .MOD, .TOD and .EVOB files are all MPEG program streams. An independent review found that JVC .TOD files are a different kind of container (an MPEG-2 transport stream), and naming the wrong container makes the video disappear. Which container is named for each?
**Answer:** .MOD and .EVOB files are opened as MPEG program streams (`-f mpeg`). .TOD files are opened as MPEG-2 transport streams (`-f mpegts`). If the caller has already named a format anywhere in that input's options, the app adds nothing. Every other file name is left to FFmpeg's own detection.
**Rules out:** naming the program-stream format for .TOD files; adding a second format option when the caller gave one earlier in the same input's options.
**Where:** `src/engine/input_format.py` (`FORMAT_BY_NAME`), `src/apple/TrimPlayer.swift` (`MediaTools.inputFormat(for:)`), `tests/test_input_format.py`. The lists of names in `src/engine/plain_copy.py` and `MacRemuxHelperApp.swift` only decide which files each tab accepts and are not changed.
**Refines:** [D-510](510-camcorder-mod-tod-and-evob-files-are-opened-as-video-and-never-guessed-from-the-name.md)
**Supersedes:** none.
