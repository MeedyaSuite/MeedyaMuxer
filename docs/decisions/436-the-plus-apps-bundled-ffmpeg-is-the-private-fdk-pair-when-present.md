# D-436 · The Plus app's bundled FFmpeg is the private FDK pair (ffmpeg-fdk and ffprobe-fdk) when both are present

**Date:** 2026-12-16
**Status:** in force; built in `src/ffmpeg_choice.py`, `src/FFmpegSide.swift`, `src/TrimPlayer.swift`, `src/remux_helper.py` and `BuildApp.command` (not yet reviewed)

**Question:** The private Plus app carried the public LGPL pair plus a lone `ffmpeg-fdk`. The new private FFmpeg 9.1 build has FDK AAC, xHE-AAC, Opus, zscale and the IAMF writer, but the "bundled side" only knew the LGPL pair. On a Mac with no Homebrew FFmpeg, the Plus app could not write IAMF with Opus or use zscale. Which programs count as the bundled side in the Plus app?
**Answer:** Applied from the principle "never lose a capability". When the app holds both `ffmpeg-fdk` and `ffprobe-fdk` as runnable files, that pair is the bundled side; otherwise the bundled side is `ffmpeg-lgpl` and `ffprobe-lgpl` as before. A lone `ffmpeg-fdk` is not a pair and is ignored for this. The same-side rule, the Settings choice and the Run Log line work unchanged on whichever pair is the bundled side. The build copies and signs `ffprobe-fdk` when it sits beside `ffmpeg-fdk`. The standard app still never holds either private program: the DMG script refuses an app with either one, and the test-build check requires both in the Plus copy and neither in the normal app.
**Rules out:** treating a lone `ffmpeg-fdk` as the bundled side; the Plus app being unable to write IAMF with Opus or use zscale without an installed FFmpeg; either private program reaching a distributed build.
**Where:** `src/ffmpeg_choice.py` (`plus_pair_present`, `bundled_path`), `src/FFmpegSide.swift` (`plusSuffix`), `src/TrimPlayer.swift` (`MediaTools.bundled`), `src/remux_helper.py` (`bundled_ffmpeg_path`), `BuildApp.command`, `tools/make_dmg.zsh`, `tools/make_test_build.zsh`, `tests/test_ffmpeg_automatic_choice.py`, `tests/test_test_build.py`, `tests/test_dmg.py`.
**Refines:** D-432, D-423.
**Supersedes:** none.
