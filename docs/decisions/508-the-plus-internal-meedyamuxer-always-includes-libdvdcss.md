# D-508 · The Plus internal MeedyaMuxer always includes libdvdcss

**Date:** 2026-12-22
**Status:** in force

**Question:** The full Plus FFmpeg build left out libdvdcss (the library that reads copy-protected, encrypted DVDs) because whether to include it is a legal question, not a licence one. Should it be included?
**Answer:** Yes. The private "MeedyaMuxer Plus" internal build always includes libdvdcss, so that internal testing can read the owner's own encrypted DVDs. It is wanted in the next build (build 94 or 95). It is internal only: never published, never in the standard app, never in any DMG, and never given to anyone else (D-333, D-499, D-502). Using it on discs is the owner's responsibility under the law that applies to them.
**Rules out:** shipping libdvdcss in the standard app or any published file; leaving it out of the Plus build because it is unused or legally sensitive.
**Where:** `tools/build-plus-ffmpeg.zsh` and `tools/plus-ffmpeg-libs.zsh` (libdvdcss with libdvdread/libdvdnav), `BuildApp.command` (the Plus copy only), `tools/make_dmg.zsh` refusal list; issue #674.
**Refines:** [D-500](500-the-plus-ffmpeg-also-includes-libass-libbluray-and-srt-and-the-same-rule-binds-meedyaconverter.md)
**Supersedes:** none.
