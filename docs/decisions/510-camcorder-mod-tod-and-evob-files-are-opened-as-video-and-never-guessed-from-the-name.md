# D-510 · Camcorder .MOD, .TOD and .EVOB files are opened as video and never guessed from the file name

**Date:** 2026-12-22
**Status:** in force

**Question:** The full Plus FFmpeg (D-499 to D-501) includes two tracker-music libraries that claim files ending in .mod by name, so camcorder .MOD video files (an MPEG program stream) failed to open in the Plus app. Keep the libraries and fix the app, or remove the libraries?
**Answer:** Keep all components, and fix the app: when the app opens a file whose name ends in .mod, .tod or .evob (and any other camcorder program-stream name it supports), it tells FFmpeg the input is an MPEG program stream instead of letting FFmpeg guess from the name. Every place the app opens such a file for reading uses the same rule. This holds for the standard app too, so a camcorder file never depends on which FFmpeg is in use.
**Rules out:** removing libopenmpt or libmodplug from the Plus FFmpeg because of this; letting FFmpeg guess the format from the file name for these camcorder names.
**Where:** `src/engine/remux_helper.py` (probe and every FFmpeg input path), `tests/test_new_inputs.py` (the three failing .mod cases must pass).
**Refines:** [D-499](499-the-plus-ffmpeg-has-every-component-including-licence-restricted-ones-and-all-tests-run-against-it.md)
**Supersedes:** none.
**Refined by:** [D-511](511-jvc-tod-camcorder-files-are-transport-streams-so-only-mod-and-evob-are-opened-as-program-streams.md)
