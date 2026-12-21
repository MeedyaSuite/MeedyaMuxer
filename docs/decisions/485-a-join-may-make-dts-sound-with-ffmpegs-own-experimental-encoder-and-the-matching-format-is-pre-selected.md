# D-485 · A join may make DTS sound with FFmpeg's own experimental encoder, and the matching format is pre-selected

**Date:** 2026-12-20
**Status:** in force

**Question:** When clips are joined and one clip has DTS sound while the others have Dolby Digital, may MeedyaMuxer make DTS sound itself (with FFmpeg's built-in DTS maker, which is marked experimental)? D-008 said DTS is never created. A rough test showed a Dolby Digital track re-made as DTS sounds no better than re-made as Dolby Digital; the only gain is that the clips match.
**Answer:** Yes, offer it. Pre-select the matching format. For joins only, DTS may be created. The pre-selected choice is the format used by most of the running time, even if that means some clips are compressed a second time (DTS 5.1 at 1509 kbit/s per D-009, with `-strict -2`). The lossless FLAC choice is still offered beside it. Earlier direction the same day: do this wherever possible, but only without losing spatial, matrix or other unique features (spatial or object audio such as Atmos, DTS:X and IAMF; matrix-encoded surround and the Dolby EX/ES back channel; channel layout and bass channel; loudness and other special metadata). A conversion that would lose those is refused with a plain reason, and the join behaves as it does today. Night-mode values are the one agreed exception (D-486).
**Rules out:** creating DTS anywhere except a join; converting object or spatial sound; hiding the second round of lossy compression (the Run Log and the box say it); a DTS conversion whose layout `dca` cannot hold (only mono, stereo, quad(side), 5.0(side), 5.1(side); at most 48 kHz).
**Where:** plan `docs/plans/join-audio-match.md`; issue #661 (not built yet).
**Supersedes:** D-008 in part (the sentence "DTS is never created", for joins only).
**Related:** D-002, D-005, D-007, D-016, D-018, D-044, D-113, D-155, D-308 (all still stand), and D-009 and D-327 (D-327 is about oversized re-encodes, not joins).

**Superseded in part by:** [D-492](492-the-pre-selected-join-audio-format-is-the-single-longest-clips-and-aac-and-alac-join-the-formats-a-join-can-make.md)

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
