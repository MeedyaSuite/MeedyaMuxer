# D-111 · Filler data is dropped for good by MKVToolNix: harmless to playback, but the file is not byte-identical

**Date:** 2026-12-02
**Status:** in force

**Question:** D-108 said access-unit delimiters and filler data, which mkvmerge drops, "can be created again exactly". The independent review R19-A measured filler data and found that false for filler. What is true, and what does the app say? (#218 item 4)
**Answer:** measured on a generated constant-bit-rate H.264 file (2 December 2026): 49 filler units, about 488 KB, became 0 units and 2.3 KB after mkvmerge, and FFmpeg's transport-stream writer does not put filler back (0 units). So filler is NOT created again, and the constant-bit-rate property (a fixed rate kept by padding) no longer holds. Playback is unaffected: filler carries no picture. Delimiters are unchanged from D-108: they are put back by the transport-stream writer. The app keeps not naming either as a lost detail, and the guide, the code comment and the tests now say this plainly. D-108's reasoning about delimiters stands; its sentences that filler "can be created again exactly" and that the file keeps the same properties do not.
**Rules out:** claiming that dropped filler data can be made again; claiming a constant-bit-rate file is unchanged after MKVToolNix; reporting the dropped filler as a lost detail (still not one).
**Where:** `tests/test_aud_filler.py` (`FillerDataTests`); comment in `src/inventory.py`; the User Guide paragraph on picture boundary markers. (D-108 named `src/plain_copy.py` as holding a comment; only `src/inventory.py` does.)
**Supersedes:** D-108 in part (its statements that filler data is recreated and that the properties are kept).

**Issue:** [#218](https://github.com/MeedyaSuite/MacRemuxHelper/issues/218)
