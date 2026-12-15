# D-420 · A video whose source opens with a leading picture before its first key picture passes the start check when the first key picture matches

**Date:** 2026-12-15
**Status:** in force

**Question:** The Prince of Egypt remux stopped with "Track 1 start offset changed from 1/1000 to 21/500 seconds". The source video opens with a stray leading picture stamped 0.001 s, before its first key picture at 0.042 s. The MP4 starts at that key picture, 0.042 s, the same place. Should that stop the job?
**Answer:** Applied from the principles (never refuse a good file over a difference that changes nothing a person sees or hears). When the earliest-picture comparison fails, the check now compares the first key picture of each file. If they match to the usual tolerance, the file passes and the Run Log says in plain words that the source had a leading picture before its first key picture. If the key picture cannot be read or has moved, the original failure stands.
**Rules out:** failing a job because a source opens with leading pictures; hiding that difference; accepting a real shift of the first key picture.
**Where:** `first_keyframe_time` and `verify_video_offset` in `src/remux_helper.py`; `tests/test_joining.py` (`LeadingPictureStartTests`).
**Refines:** none.
**Supersedes:** none.
