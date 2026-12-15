# D-423 · The private Plus FFmpeg is built by FFmpeg-complete from the newest FFmpeg, FDK AAC (with xHE-AAC), Opus and zimg, and stays a helper

**Date:** 2026-12-15
**Status:** in force

**Question:** The Plus FFmpeg cannot write IAMF sound with Opus inside the movie because it was built without the Opus encoder. How is the new one built, and with what?
**Answer:** Owner's choices, 15 December 2026 (question tool): the Plus FFmpeg is built by FFmpeg-complete, not by a one-off script in MeedyaMuxer, from FFmpeg 9.1, FDK AAC 3.0.0 including its xHE-AAC library (built in, no feature button until decided), Opus 1.6.1 and zimg (so HDR chapter pictures get exact colours through zscale). Settled from the principles and listed: it stays a helper for FDK AAC jobs and chapter pictures (everything else keeps the installed FFmpeg), and GStreamer is not bundled now (tracker issue). The build is LGPL (no GPL, no nonfree flag) with build checks listed in FFmpeg-complete issue 10. The sources downloaded for a one-off build stay in `build/tool-builds/plus-ffmpeg-91/` unused.
**Rules out:** a one-off FFmpeg build inside MeedyaMuxer; x265 or any GPL part in the Plus build now; making the Plus FFmpeg the only FFmpeg; bundling GStreamer now.
**Where:** FFmpeg-complete issue 10; MeedyaMuxer #583; `src/chapter_pictures.py` (bundled zscale, to do).
**Refines:** see Supersedes line.
**Supersedes:** none. Refines [D-403](403-ship-our-own-lgpl-ffmpeg-with-zimg-in-the-public-app-if-the-licence-rules-are-met-otherwise-only-in-the-private-plus-copy-with-credits-in-the-app.md) and [D-333](333-every-build-also-makes-a-private-meedyamuxer-plus-copy-that-is-never-published.md).
