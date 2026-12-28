# D-591 · Tracks the person paired are matched by their slot, and only an unpaired clip is matched by its exact words first

**Date:** 2026-12-28
**Status:** in force

**Question:** D-586 took the one track that says its layout exactly before the track in the same position, so two same-language tracks paired by position (for example AC-3 5.1 with PCM 5.1, and PCM 5.1 with E-AC-3 5.1) were silently crossed in an MKV, and a PCM clip with a converted second track was refused. What decides which track goes where?
**Answer:** A clip the person paired carries a slot number on every track (kept through a conversion by `convert_join_audio`): `align_join_tracks` takes the track placed in each slot first, whenever it agrees with the wanted signature. Only a clip with no slots (nobody paired it) takes the one exact match first, as D-586 decided. Measured in an MKV: paired rows keep their own tone (row 1 300 Hz, row 2 350 Hz) at the start and after the join, for five arrangements of AC-3, E-AC-3 and PCM.
**Rules out:** matching a paired clip's tracks by the exact words of their layout; crossing tracks the person paired.
**Where:** `align_join_tracks` in `src/engine/remux_helper.py`; `PairedSameLanguageTracksStayPairedTests` in `tests/test_join_pcm_speaker_layout.py`.
**Refines:** D-586 (the exact match is now for unpaired clips only).
**Supersedes:** none.

**Issue:** [#736](https://github.com/MeedyaSuite/MeedyaMuxer/issues/736)
