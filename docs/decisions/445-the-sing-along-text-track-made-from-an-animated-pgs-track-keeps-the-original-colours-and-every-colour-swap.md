# D-445 · A sing-along text track made from an animated PGS subtitle track keeps the original colours and every colour swap

**Date:** 2026-12-16
**Status:** in force

**Question:** The app is to turn an animated sing-along PGS subtitle track (bitmap pictures redrawn up to 24 times a second) into a clean text track by reading it with OCR (text recognition) and merging repeated frames into one cue per lyric line, with word timing. Which parts of the original look must the text track keep? (owner, 16 December 2026, in chat)
**Answer:** The original colours and every colour swap are kept, because the colours show which parts of the song are being sung. For each word (or finer, if the sweep is finer) the track records the colour before it is sung, the colour once it is sung, and the exact time of the swap, taken from the real pixel colours of the picture and not from OCR text. Where an output format cannot hold two colours with timing, the app says so plainly and keeps the bitmap sidecar (`.sup` file) as the full-fidelity copy; colours are never dropped silently. Sparkles and the grey strip behind the text are not part of the text track.
**Rules out:** a plain-text track that loses the colours; guessing colour from OCR text tags alone; dropping the swap times; burning the subtitles into the picture; shipping in build 89 (the owner is trying build 89's test builds, D-444; this goes into a later build).
**Where:** issue #598 (design by an Opus agent, then a Sonnet build, then an Opus review); not yet implemented.
**Supersedes:** none.
**Refines:** [D-442](442-changing-dolby-vision-7-to-8-1-in-a-file-with-pgs-subtitle-tracks-keeps-the-frame-rate-leaves-empty-tracks-out-of-exports-and-refuses-an-unapproved-full-second-layer-before-copying-the-video.md).
