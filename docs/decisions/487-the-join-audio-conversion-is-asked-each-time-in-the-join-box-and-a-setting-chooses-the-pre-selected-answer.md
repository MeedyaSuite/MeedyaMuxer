# D-487 · The join audio conversion is asked each time in the join box, and a Setting chooses the pre-selected answer

**Date:** 2026-12-20
**Status:** in force

**Question:** Should the person be asked about the audio conversion every time a join needs one, or should a Setting decide it automatically?
**Answer:** Ask each time, in the existing "Choose how to join the audio" box, plus a Setting that chooses which answer is pre-selected. The Setting's default is "Match the format of most of the running time" (D-485); lossless FLAC (or PCM) stays one click away, and a choice that fails the gate (D-486) is not shown. When two or more output tracks differ, there is one choice per track. The Setting never skips the box.
**Rules out:** converting audio in a join without the person seeing the box; a new tab; a Setting that hides the second-round-of-compression warning.
**Where:** plan `docs/plans/join-audio-match.md`, stage 4; issue #661 (not built yet).
**Supersedes:** nothing.
**Related:** D-002, D-005, D-007, D-016, D-485.

**Superseded in part by:** [D-492](492-the-pre-selected-join-audio-format-is-the-single-longest-clips-and-aac-and-alac-join-the-formats-a-join-can-make.md)

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
