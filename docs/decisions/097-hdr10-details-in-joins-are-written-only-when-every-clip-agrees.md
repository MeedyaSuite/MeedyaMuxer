# D-097 · HDR10 details are written as a file's own in a join only when every clip states the same ones, and not at all when they change during a file

**Date:** 2026-12-02
**Status:** in force

**Question:** HDR10 details found only inside the video (not in the file's own tags) were written as the file's own for HEVC in a copy, but not in an MKV join, not for H.264, and an MP4 or MOV join wrote the first clip's details for the whole file even when a later clip stated others. What is written, and when? (#193)
**Answer:** applied from the owner's principle never to write a wrong value, not asked. (1) H.264 is treated as HEVC is: the messages are found in the first picture and written as MKV tags or as `mdcv` and `clli` boxes in the sample entry. (2) The whole video track is read once (`stream_hdr_sets`: every SEI unit of type 137 and 144, read in pieces from FFmpeg); if either message has more than one distinct value, none is written and the Run Log says "The HDR10 details inside video track N change during the file (K different sets), so none is written as the file's own. The video keeps its own." (3) In a join, each clip's details are what its own tags state plus what its video states inside. Clips whose own tags state different details are refused before the file is made (one file states one set). Clips whose video states different details, or a clip whose details change, write none, and the Run Log names the clips. Where every clip agrees, an MKV join gets the details from `mkvpropedit` on the joined file (checked after writing; without MKVToolNix the Run Log says they are not written), and an MP4 or MOV join as before from the joined file's first picture. The reader of the messages is fuzzed (`tests/test_fuzz_parsers.py`).
**Rules out:** writing one clip's details for a file that holds others; guessing a set for details that change; refusing a join only because its video states details inside.
**Where:** `src/remux_helper.py` (`in_stream_hdr`, `stream_hdr_sets`, `sei_hdr_payloads`, `join_hdr`, `write_join_mkv_hdr`, the `stream_hdr` argument of `remux`, the join `finish`); `tests/test_hdr10_193.py`; `tests/hdr_box_check.swift`; the guide, "Video HDR".
**Supersedes:** nothing.

**Issue:** [#193](https://github.com/MeedyaSuite/MacRemuxHelper/issues/193)
