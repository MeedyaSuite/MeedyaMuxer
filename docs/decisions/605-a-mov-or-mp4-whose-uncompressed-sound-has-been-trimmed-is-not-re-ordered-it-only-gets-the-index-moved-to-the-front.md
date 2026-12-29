# D-605 · A MOV or MP4 whose uncompressed sound has been trimmed is not re-ordered: it only gets the index moved to the front

**Date:** 2026-12-28
**Status:** in force

**Question:** An independent review (round 3) found that a MOV with uncompressed (PCM) sound that had been trimmed (an edit list starting or ending part-way through the sound, as a video editor or `ffmpeg -ss` makes) was refused on chapter save, title edit and metadata save with "The pictures or sound of the copy differ from the original", although build 111 saved it. D-601 said that comparing the PCM sound as one hash of its bytes made the check independent of how packets are cut. That is true only for an untrimmed track: FFmpeg applies the edit list by dropping whole PCM packets that lie outside it and cutting packets by chunk, so once the chunks are regrouped the bytes it shows differ, and `initial_padding` changes with the chunk positions. Should a trimmed PCM file still be re-ordered?
**Answer:** No (owner, 28 December 2026: "Old order for trimmed PCM"). A file with a PCM sound track whose edit list is anything other than "the whole sound from its very start, optionally after one empty (delay) edit" is not re-ordered: it gets the plain index move exactly as in build 111, with the same packets as before. The Run Log says "The data of the tracks was left in its old order: its uncompressed sound has been trimmed (cut at the start or end)." on the first save and when the file is already web-optimised; the same stable sentence is what the repair scan shows. Untrimmed PCM and PCM with only a delay still get the full time-ordered rewrite. Also: the per-stream whole-sound hash in the chapter save now reads the stored bytes with `-ignore_editlist 1`, as the other whole-track hash already did (harmless: a damaged byte is still caught).
**Rules out:** re-ordering a trimmed PCM track; loosening the comparison for trimmed tracks; refusing the save; the statement in D-601 that the whole-hash comparison alone made PCM re-ordering safe for every file.
**Where:** `_plays_whole_sound`, `TRIMMED_PCM_REASON` and `_layout_tracks` in `src/engine/mp4_edits.py`; `packet_digest` in `src/engine/chapter_save.py`; tests in `tests/test_mp4_layout_trimmed_pcm.py`.
**Refines:** D-601, D-604.
**Supersedes:** none.
**Refined by:** [D-608](608-a-sound-only-pcm-file-is-saved-and-trimmed-mu-law-a-law-and-none-tagged-pcm-keep-the-old-order-too.md)

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
