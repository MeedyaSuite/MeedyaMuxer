# D-433 · "Can do more" means everything the bundled FFmpeg can do and at least one more; ffmpeg and ffprobe always come from the same side

**Date:** 2026-12-15
**Status:** in force; built in `src/ffmpeg_choice.py` (issue #590, not yet reviewed)

**Question:** D-432 says an installed FFmpeg that "can do more" is used first. How is "more" measured, and what if the two are mixed?
**Answer:** Applied from the owner's principles (when unsure, never lose a working option) and the instruction given with the build: four abilities are compared, read from the program itself: FDK AAC (`libfdk_aac`), zscale, Opus (`libopus`) and the IAMF writer. The installed FFmpeg is used first only when it has every ability the bundled one has and at least one more. Otherwise the bundled one is used. With no bundled one, the installed one is used as before. `MEEDYA_FFMPEG_DIR` still wins over all of this. ffmpeg and ffprobe always come from the same side. The Settings choice "FFmpeg to use" (automatic, bundled, installed; default automatic) forces a side; a forced side that is missing falls back to the other with a Run Log note. The Run Log names the side used and why in one line.
**Rules out:** mixing an installed ffmpeg with a bundled ffprobe; choosing the installed one when it lacks something the bundled one can do.
**Where:** `src/ffmpeg_choice.py` (`decide`, `pick`), `src/media_analysis.py` (`find`), `src/remux_helper.py` (`tool`), `src/ChapterPictures.swift` (`FFmpegChoiceSetting`), `src/MacRemuxHelperApp.swift`, `tests/test_ffmpeg_automatic_choice.py`.
**Refines:** D-432.
**Supersedes:** none.
**Refined by:** D-434.
