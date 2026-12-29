# D-601 · Uncompressed sound is compared as one hash of its bytes after the re-order, and ipcm and fpcm take their bit depth from the pcmC box

**Date:** 2026-12-28
**Status:** in force

**Question:** An independent review of D-597 found that a chapter save was refused ("The pictures or sound of the copy differ from the original") on ordinary MOV files with uncompressed (PCM) sound, such as H.264 with 16-bit PCM, when the web-optimised setting is on (the default). The new chapter text lies far from its picture, so the time-ordered re-order runs and groups the PCM sound into other chunks. FFmpeg cuts PCM packets by chunk, so the same sound arrived in a different number of packets (2813 became 2820) and the packet-by-packet check failed although every byte and every decoded sound was identical. Two smaller faults came with it: two sets both named `PCM_FORMATS` hid each other, so mono and stereo µ-law and A-law MOV files were no longer web-optimised; and 24-bit, 32-bit and float PCM in MP4 (`ipcm`, `fpcm`) were taken to have 16-bit values because the real bit depth is in the `pcmC` box. What should the code do?
**Answer:** Applied from the review and the principles "never lose the only good copy" and "when unsure, change nothing" (not asked). (1) After a re-order, uncompressed sound of an MP4 or MOV is compared as one hash of all its stored bytes, so where the packets are cut no longer matters; every other track keeps the strict packet-by-packet check. (2) The set of formats used to compare whole tracks is named `PCM_COMPARE_FORMATS`, apart from `PCM_FORMATS` (the formats whose frame size is read from the sound description), so they cannot clash; µ-law and A-law are not given a frame size, so those files behave as in build 111. (3) For `ipcm` and `fpcm` the frame size is the channels times the bytes of the sample size in the `pcmC` box; with no readable `pcmC` the size is not guessed. Not done (recorded as findings): comparing the sample-description number (`stsc`) after the re-order, and logging the "more than 12 million samples" note when the index is already in front.
**Rules out:** comparing PCM sound packet by packet after the samples were regrouped; two sets sharing one name; assuming 16 bits for `ipcm` and `fpcm`.
**Where:** `packet_digest` in `src/engine/chapter_save.py`; `PCM_COMPARE_FORMATS`, `_pcm_box_bits` and `_pcm_frame_size` in `src/engine/mp4_edits.py`; tests in `tests/test_mp4_layout_pcm_compare.py`.
**Refines:** D-597.
**Refined by:** D-602 (the two items not done here), D-605 (a trimmed PCM track is not re-ordered).
**Supersedes:** none.

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
