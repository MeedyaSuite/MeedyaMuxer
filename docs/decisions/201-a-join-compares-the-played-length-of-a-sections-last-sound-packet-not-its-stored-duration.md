# D-201 · A join compares the played length of a section's last sound packet, not its stored duration

**Date:** 2026-12-06
**Status:** in force

**Question:** FFmpeg 9.1's encoders (and Apple's) store the last sound packet of a track as one whole frame and mark the unused samples at its end (the end padding). MKVToolNix may store only the part that plays, with the same mark. The join check compared stored lengths and refused the second form, so joins fell back to the slower FFmpeg route, lost exact starts and regional language tags, or failed. What does the check compare?
**Answer:** What the packet plays: its stored duration, less the end padding when the packet is stored as one whole frame (the frame length is read from the section's own sound). Only the section's last packet is judged this way, and only to the tolerance the check already had (2 ms). The padding mark itself, the content hash, the order, the timing and the start skip are compared exactly as before. A packet that plays a different length than in the source, shorter or longer, still fails the join check. The older allowance (a short last AAC packet that arrives as a full frame) is unchanged and still says how many samples were added.
**Rules out:** loosening the duration tolerance; skipping the duration check for a last packet; changing the overlap check's spans (not needed, and it would only make that check more lenient); trusting stored duration alone.
**Where:** `same_played_length` in `verify_join_packets`, `src/remux_helper.py`; `tests/test_join_played_length.py`.
**Supersedes:** nothing. Needs an Opus review (a join safety check).

**Issues:** [#361](https://github.com/MeedyaSuite/MacRemuxHelper/issues/361), [#362](https://github.com/MeedyaSuite/MacRemuxHelper/issues/362)
