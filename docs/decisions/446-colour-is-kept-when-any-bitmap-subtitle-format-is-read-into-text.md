# D-446 · Colour is kept when any bitmap subtitle format is read into text

**Date:** 2026-12-16
**Status:** in force

**Question:** D-445 says a sing-along text track made from animated PGS keeps the original colours and colour swaps. Does the same hold for the other bitmap subtitle formats the app reads (DVB-Sub, `.sup`, VobSub and any others)? (owner, 16 December 2026, in chat: "same applies re colour retention from captions for all bitmap based input formats, including DVB-Sub (where colours often indicate different people speaking), sup, vobsub etc")
**Answer:** Yes. Whenever the app reads a bitmap subtitle into text (OCR), the original colours of each run of text are kept. The colour comes from the real pixel colours of that text in the picture, not from guessing. In DVB-Sub the colours often tell speakers apart; in sing-along PGS they mark the sung parts. Where an output format cannot hold colour, the app says so plainly and keeps the bitmap original beside the output; colour is never dropped silently. The setting that chooses the output format decides how colour is written (for example font tags or styles), and a plain-text output is allowed only when the user chose it.
**Rules out:** an OCR path that turns coloured subtitles into colourless text without saying so; guessing speakers; keeping colour only for PGS.
**Where:** issue #INSERT; not yet implemented. The current behaviour for each format is unmeasured (a first test on PGS showed a colour tag on some cues only).
**Supersedes:** none.
**Refines:** [D-445](445-the-sing-along-text-track-made-from-an-animated-pgs-track-keeps-the-original-colours-and-every-colour-swap.md).
