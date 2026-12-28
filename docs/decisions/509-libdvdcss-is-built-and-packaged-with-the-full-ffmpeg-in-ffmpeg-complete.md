# D-509 · libdvdcss is built and packaged with the full FFmpeg in FFmpeg-complete

**Date:** 2026-12-22
**Status:** in force

**Question:** Is libdvdcss part of FFmpeg itself, and where should it come from for MeedyaMuxer Plus?
**Answer:** libdvdcss is not an FFmpeg switch of its own. It is the companion library that FFmpeg's DVD reading (through libdvdread and libdvdnav) uses to read copy-protected DVDs; libdvdread normally loads it by itself at run time. So it belongs with the full FFmpeg: FFmpeg-complete builds and packages libdvdcss with the full all-components build for each platform where it can be built, and MeedyaMuxer Plus takes it from there with the FFmpeg (D-503). Until FFmpeg-complete's automation exists, MeedyaMuxer's own recipe builds it (D-508). It stays internal only (D-499, D-502, D-508).
**Rules out:** libdvdcss in the licence-clean public build, the standard app or anything published; a separate hidden copy outside the FFmpeg-complete package.
**Where:** FFmpeg-complete issue #10 (full-build components list); `tools/plus-ffmpeg-libs.zsh` here for now.
**Refines:** [D-508](508-the-plus-internal-meedyamuxer-always-includes-libdvdcss.md), [D-503](503-ffmpeg-complete-watches-for-ffmpeg-releases-and-builds-every-platform-automatically-and-apps-fetch-from-it.md)
**Supersedes:** none.
