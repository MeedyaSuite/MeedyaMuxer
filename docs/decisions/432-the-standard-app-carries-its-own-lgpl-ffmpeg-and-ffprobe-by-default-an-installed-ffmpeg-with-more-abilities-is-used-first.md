# D-432 · The standard app carries its own LGPL FFmpeg and ffprobe by default; an installed FFmpeg that can do more is used first

**Date:** 2026-12-15
**Status:** in force; building it is queued (https://github.com/MeedyaSuite/MeedyaMuxer/issues/590), and publishing still needs the licence conditions of D-403 met

**Question:** Why not put ffmpeg and ffprobe in the standard app by default, with only the parts that may be distributed?
**Answer:** Owner's direction, 15 December 2026: do it. Principle: put as much as is allowed inside the app, so people have what they need from the first launch. (1) The standard app carries our own LGPL ffmpeg and ffprobe (D-403 build: no GPL, no non-free, with zimg/zscale and libopus). (2) Choosing between ours and the person's installed FFmpeg: if the installed one can do more of the things we care about (for example FDK AAC, zscale, libopus, the IAMF writer), it is used first; otherwise ours is used, so the app always has a working FFmpeg. (3) The person can force one or the other in Settings; the default is the automatic choice above. (4) The Plus copy carries its own richer FFmpeg as D-423 says.
**Rules out:** relying only on the person's FFmpeg in the standard app; ever shipping FDK AAC or any GPL/non-free part in the public app (D-117, D-403); publishing before the D-403 conditions (source link D-421/D-430, licence text, notices) are met.
**Where:** `src/ffmpeg_choice.py`, `src/media_analysis.py`, `BuildApp.command`, `src/CatalogSettings.swift`, `docs/USER_GUIDE.md` (to be changed).
**Refines:** D-403 (default and order of use); D-200 (the installed copy is no longer the only one).
**Supersedes:** none.
