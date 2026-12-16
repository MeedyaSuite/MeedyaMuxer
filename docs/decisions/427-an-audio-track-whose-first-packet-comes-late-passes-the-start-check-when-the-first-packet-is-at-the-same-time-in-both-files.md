# D-427 · An audio track whose first packet comes late passes the start check when the first packet is at the same time in both files

**Date:** 2026-12-15
**Status:** in force

**Question:** The Prince of Egypt remux stopped with "Track 20 start offset changed from 0.000000 to 25.306000 seconds". The Dutch and Hebrew AC-3 tracks have no sound until 25.3 s (the dub opens after the logos). Matroska reports their start as 0; the MP4 states the real 25.306. Should that stop the job?
**Answer:** Applied from the principles (never refuse a good file over a difference that changes nothing a person hears). When the reported start offsets differ, the check compares the time of the first packet in each file. If they are the same to the usual tolerance, the track starts in the same place and passes, and the Run Log says so in plain words. If the first packet moved, the failure stands.
**Rules out:** failing a job because a container reports a late-starting track as starting at 0; hiding the difference; accepting a real shift of the first sound.
**Where:** `verify_first_packet_offset` in `src/remux_helper.py`; `tests/test_joining.py` (`LateFirstPacketTests`).
**Refines:** none.
**Supersedes:** none.
