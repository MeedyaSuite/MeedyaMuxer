# D-456 · DVB-Sub tracks are kept as they are wherever the output can hold them; otherwise they are converted, keeping colour

**Date:** 2026-12-16
**Status:** in force

**Question:** DVB-Sub is the picture-based subtitle format used in European broadcast recordings. What should the app do with a DVB-Sub track? (owner, 16 December 2026, in chat: "proceed with the rest of the work to be able to process and work with DVB-Subs. Clarification though, if the output container (such as MKV) supports DVB-SUBS from being embedded, they should be retained... other containers should go through the processing we're now working on. this matches our previous stipulation to retain anything wherever possible")
**Answer:** Where the output file type can hold a DVB-Sub track as it is (MKV does), the original track is copied across unchanged, so nothing is lost. Where the output file type cannot hold it (MP4 and MOV cannot), the app reads the track into text and writes a text subtitle track that keeps the colour of each line (D-446, D-449), and the original picture track is kept beside the output as a sidecar file where that is possible (D-445 and D-446 already say never to drop colour silently). The same rule, "keep the original wherever the output can hold it", is the existing rule for every other bitmap subtitle format.
**Rules out:** reading a DVB-Sub track into text when the output could simply keep it; dropping the track or its colours without saying so; treating DVB-Sub differently from PGS or VobSub on this point.
**Where:** issue #601 (colour for every bitmap format); build 91 branch `b91-dvb`. Measured first on 16 December 2026 with a 10-minute cut of a real broadcast recording: the existing reader returns one colour per line (white, yellow, cyan, green). Whether a real job routes a DVB track to that reader was not yet measured when this was written.
**Supersedes:** none.
**Refines:** [D-446](446-colour-is-kept-when-any-bitmap-subtitle-format-is-read-into-text.md).
