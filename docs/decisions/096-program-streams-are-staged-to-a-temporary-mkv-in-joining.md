# D-096 · DVD and camcorder files (program streams) are joined through a temporary MKV, and the pieces of a DVD title are refused

**Date:** 2026-12-02
**Status:** in force

**Question:** Joining took television recordings (transport streams) but not DVD and camcorder files (program streams: VOB, MPG, EVO, MOD, TOD, VRO). Should it, and how? (#192)
**Answer:** applied from the owner's principles (nothing re-encoded, the original is only read, refuse rather than guess), not asked. (1) Joining accepts `.vob .mpg .mpeg .evo .evob .mod .tod .vro` (`plain_copy.PROGRAM_STREAMS`, `JOIN_FILES`); Metadata and Properties keep their own lists. (2) Each is copied into a temporary MKV beside the output with the same copy and checks as a television recording (`stage_television_clips`), then joined as an MKV clip. What the file holds decides, not its name: a transport stream takes the television route, a program stream the program-stream route, anything else is refused. A program stream with several programmes is refused. The original is never written and the staging folder is removed. (3) A piece of a DVD title (`VTS_NN_k.VOB`, k 2 or more) placed straight after the previous piece from the same folder is refused before anything is copied: the pieces are one recording cut at arbitrary bytes. A later piece on its own is refused with that remark if its copy does not begin on a keyframe. (4) DVD PCM sound is not refused: as in Remuxing it is written as plain PCM of the same samples, which the join then carries (the plan expected a refusal; measured otherwise).
**Rules out:** joining the pieces of a DVD title as separate clips; judging a file by its extension alone; writing to the original; Metadata or the clip player opening program streams.
**Where:** `src/plain_copy.py` (`PROGRAM_STREAMS`); `src/remux_helper.py` (`JOIN_FILES`, `stage_television_clips`, `refuse_dvd_pieces`, `refuse_later_dvd_piece`); `src/MacRemuxHelperApp.swift` (`MediaTypes.joinTypes`); `tests/test_program_stream_joins.py`; the guide, Joining.
**Supersedes:** nothing.

**Issue:** [#192](https://github.com/MeedyaSuite/MacRemuxHelper/issues/192)
