# D-081 · Apple spatial audio copies keep languages and chapters, and are checked

**Date:** 2026-12-01
**Status:** in force

**Question:** does the copy of Apple spatial audio (APAC) with macOS keep each track's language and the chapters, and what if it does not (#59, #62)?
**Answer:** applied from D-046 (write back what a copy loses), D-044 and D-032 (name what cannot be kept and ask), not asked. Measured on generated APAC files from AVAssetWriter, in every copy to M4A, MOV and MP4: the three-letter language and the regional language (en-GB) are kept; the chapters are kept in a copy of every track, but a sound-only copy left the chapter text track behind. The sound-only copy now carries the chapter list too. After each copy the app reads the languages and chapters back and names any that are missing; the user must agree before the file is saved. Nothing needed writing back after the copy, because the copy itself keeps them.
**Rules out:** the old general warning "macOS may not keep languages or chapters" in place of a check; dropping chapters from a sound-only copy.
**Where:** `chosen` in `src/AppleAudioCopy.swift`; `apple_copy_losses` in `src/remux_helper.py`; `plan` in `src/audio_export.py`; tests `tests/test_apple_copy_details.py` and the generator `tests/apac_fixture.swift`.
**Supersedes:** nothing.

**Issue:** [#59](https://github.com/MeedyaSuite/MacRemuxHelper/issues/59)
