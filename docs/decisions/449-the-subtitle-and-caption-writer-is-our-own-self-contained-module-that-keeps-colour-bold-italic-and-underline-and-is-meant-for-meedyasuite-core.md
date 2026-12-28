# D-449 · The subtitle and caption writer is our own self-contained module, keeps colour, bold, italic and underline, and is meant to move into MeedyaSuite-core

**Date:** 2026-12-16
**Status:** in force

**Question:** FFmpeg's text-subtitle encoder for MP4 and MOV drops colours, and Apple's own writer only works on Apple devices. Should MeedyaMuxer write subtitle and caption files with its own writer, kept so it can later be part of MeedyaSuite-core? (owner, 16 December 2026, in chat: "we could create our own subtitle/caption writer (which could eventually be part of MeedyaSuite-core) and have that create the captions, and keep colour and formatting (bold, italics, underline etc)")
**Answer:** Yes. The writer is our own code, in one self-contained package inside the worker (`src/engine/`): Python standard library only, no imports from the worker's main file or any app code, a plain data model in (cues made of text runs with colour, bold, italic, underline, position and times) and writers out (timed text in MP4/MOV, ASS, WebVTT, TTML, SRT with its honest limits), its own README and tests. Where a format cannot hold a feature, the writer says so and the caller keeps the original. Apple-only pieces (AVFoundation checks, Vision text recognition) stay outside the package. It is the shared conversion logic of D-307: when MeedyaSuite-core is ready it is lifted there and the apps call it from there. First use: the sing-along track (D-445, D-448, branch `b90-sing`); next: all styled text subtitles going to MP4/MOV (issue #602).
**Rules out:** relying on FFmpeg's mov_text encoder for styled text; making the writer depend on Apple frameworks; growing a second copy of the writer in another app.
**Where:** branch `b90-sing`; issues #598, #602.
**Supersedes:** none.
**Refines:** [D-307](307-encoding-decoding-and-conversion-logic-is-built-once-in-meedyasuite-core-where-possible-and-the-apps-use-that-one-implementation.md), [D-445](445-the-sing-along-text-track-made-from-an-animated-pgs-track-keeps-the-original-colours-and-every-colour-swap.md).
