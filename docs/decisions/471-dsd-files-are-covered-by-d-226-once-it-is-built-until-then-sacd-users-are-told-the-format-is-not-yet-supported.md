# D-471 · DSF and DFF files are covered by D-226 once it is built; until then SACD users are told the format is not yet supported

**Date:** 2026-12-18
**Status:** in force

**Question:** [D-469](469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md) says DSF and DFF audio files are "already handled" under [D-226](226-dsd-monkeys-audio-tak-and-als-convert-losslessly-to-flac-only-when-a-setting-that-is-off-by-default-is-on.md). A review found D-226 is not built yet and the code has no DSD handling. What should the SACD refusal message say?
**Answer:** The sentence in D-469 is corrected: DSF and DFF files are covered by D-226 once it is built. Until then, a person who gives MeedyaMuxer an SACD image is told that SACD images are not supported, and that ready-made DSF or DFF files are not supported yet either. Nothing else in D-469 changes. Two planning notes belong with it. First, D-469 narrows [D-432](432-the-standard-app-carries-its-own-lgpl-ffmpeg-and-ffprobe-by-default-an-installed-ffmpeg-with-more-abilities-is-used-first.md) for discs: an installed FFmpeg is not used to read discs. Second, the LGPL-only FFmpeg the app ships ([D-403](403-ship-our-own-lgpl-ffmpeg-with-zimg-in-the-public-app-if-the-licence-rules-are-met-otherwise-only-in-the-private-plus-copy-with-credits-in-the-app.md)) cannot include libdvdread, so FFmpeg's DVD-Video reader is out either way.
**Rules out:** telling people that DSF or DFF files already work; using FFmpeg's DVD-Video reader for discs.
**Where:** nothing built yet; the SACD refusal message will be written with the disc work (issue #619).
**Supersedes:** none (it corrects one sentence of D-469; D-469 itself is not edited except for the back-pointer line).
