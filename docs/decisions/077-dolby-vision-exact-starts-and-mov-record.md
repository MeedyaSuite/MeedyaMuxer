# D-077 · Dolby Vision video starts exactly like other HEVC, and a join into MOV keeps its Dolby Vision record

**Date:** 2026-12-01
**Status:** in force

**Question:** can a section of Dolby Vision video start on any frame, and can a join of Dolby Vision clips be written to MOV (#74)?
**Answer:** applied from the owner's request on 1 December 2026 to switch Dolby Vision back on (relayed by the coordinating session, not a new question), D-073 and D-076, and the principle "never lose the only good copy; when unsure, change nothing". Measured on generated clips (profile 8.1 with a different Dolby Vision data block for each shot, and profile 5): the plain join into MKV and MP4 already passed its checks, and into MOV it failed because FFmpeg's MOV writer leaves out the Dolby Vision configuration box that its MP4 writer keeps. The box is now written into the MOV from the source's own record after the file is made, and checked. Dolby Vision video no longer starts at the keyframe by rule: the per-picture Dolby Vision data (unit type 62) is copied onto re-compressed pictures, read back and compared, and the same exact-start methods apply as for other HEVC. A second layer (unit type 63, as in profile 7) still starts at the keyframe, with the reason. The earlier note F, "Exact starts for Dolby Vision wait for a fix (#74)", is gone. The reported fault that "clips with real RPU data fail the joined-MKV check" could not be reproduced with generated data.
**Rules out:** starting Dolby Vision at the keyframe only because it is Dolby Vision; writing a Dolby Vision video into MOV without its configuration record; copying a Dolby Vision second layer.
**Where:** `DOLBY_COPY` in `src/lossless.py`; `dovi_records` in `remux` in `src/remux_helper.py`; `choose_start_method` in `src/exact_starts.py` and `startMethod` in `src/TrimPlayer.swift` (the Dolby Vision rule removed); tests `tests/test_picture_metadata.py`.
**Supersedes:** D-065, in part: its Dolby Vision keyframe rule. D-073, in part: Dolby Vision stays switched off.

**Issue:** [#74](https://github.com/MeedyaSuite/MacRemuxHelper/issues/74)
