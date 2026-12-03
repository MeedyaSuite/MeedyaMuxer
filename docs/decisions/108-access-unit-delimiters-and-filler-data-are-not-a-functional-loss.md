# D-108 · Access-unit delimiters and filler data are not a functional loss

**Date:** 2026-12-02
**Status:** in force

**Question:** mkvmerge drops access-unit delimiters (H.264 unit type 9, HEVC type 35) and filler data (H.264 type 12, HEVC type 38). Is that a loss the app must report or refuse? (owner request, 2 December 2026)
**Answer:** no. They only mark where a picture begins in a raw stream and pad it; MKV and MP4 already keep each picture as its own packet, and they can be created again exactly. Measured on generated files (2 December 2026): an H.264 MP4 with a delimiter at each of its 50 pictures has 0 of 50 after mkvmerge; FFmpeg's transport-stream writer puts one in front of every picture again (50 of 50) from the MP4 and from the MKV, and the same for HEVC (50 of 50). The app writes no transport stream of video, so no path of its own needs to re-insert them; the copy check, the inventory check and the join packet checks do not name them as a lost detail (tests/test_aud_filler.py). Where B2's retry (force_passthrough_packetizer) runs in a MKVToolNix join, packets stay byte-identical where feasible, so delimiters and filler are kept there. If the app ever offers a transport stream output, it must be checked for delimiters then.
**Rules out:** reporting, refusing or asking about dropped delimiters or filler data.
**Where:** `tests/test_aud_filler.py`; the checks in `src/inventory.py` and `src/plain_copy.py` (comments).
**Supersedes:** nothing.

**Issue:** none: no gap was found.

**Superseded in part by:** D-111
