# D-604 · Uncompressed sound is re-ordered one chunk at a time, not one frame at a time, so a long PCM file is no longer stopped by the 12 million sample limit

**Date:** 2026-12-28
**Status:** in force

**Question:** Uncompressed 16-bit sound in a MOV or MP4 counts one sample for every audio frame, so at 48 kHz it reaches the 12 million sample limit after about 4 minutes. A file with longer PCM sound got no streaming-layout fix (the Plex fix) and could not be repaired; D-602 only made the log say so. Can the limit be fixed without needing gigabytes of memory?
**Answer:** Yes. A sound track whose samples are all one believed size (uncompressed sound whose size agrees with its sound description) is read chunk by chunk: it is cut into one piece for each second of media time (and at each change of sound description) from the chunk offsets and the time table, without listing the frames. The sizes of such a track are kept as two numbers (frame size and count), not a list. The limit now counts units: one for each sample of every other track (still read sample by sample, with every refusal unchanged) and one for each chunk of uncompressed sound. It stays at 12 million units because the memory cost of a unit did not change; a 2-hour 48 kHz file is a few thousand units. A file that still exceeds it keeps the old box-by-box move and the plain-English Run Log line from D-602. The after-the-move check is unchanged: every track's bytes (the whole sound track as one hash), sizes, description numbers and the media-box byte count are compared, and the layout is judged again. Measured on a 1-hour 48 kHz stereo 16-bit PCM MOV with a small H.264 track and a subtitle track at the tail: before, 22.6 s, 9.2 GB peak memory and no re-order; after, 1.4 s, 61 MB and re-ordered.
**Rules out:** a limit that counts every audio frame; a list of hundreds of millions of sizes or running totals; re-ordering by guessing sizes (a track whose sizes are doubtful is still refused); loosening any refusal for non-PCM tracks.
**Where:** `_SameSizes`, `_SameTotals`, `_chunk_spans`, `_sample_sizes`, `_unit_track`, `_first_sample_from`, `_layout_tracks`, `_pieces`, `_piece_runs`, `_piece_span`, `_piece_description` and `SAMPLE_LIMIT` in `src/engine/mp4_edits.py`; tests in `tests/test_mp4_layout_pcm_units.py`.
**Refines:** D-602.
**Supersedes:** none.

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
