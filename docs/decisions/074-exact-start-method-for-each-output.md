# D-074 · Exact-start method for each output: the whole table in one place

**Date:** 2026-12-01
**Status:** in force

**Question:** for a section that starts between keyframes, which method does each output and kind of video use, as one rule that can be looked up in one place?
**Answer:** applied from D-038 and D-040, not asked. What D-050, D-065, D-071, D-072 and D-073 already record is not repeated: for MKV, HEVC re-compresses (D-071); for MP4 and MOV, HEVC re-compresses, then hides a lead-in, then starts at the keyframe, with the settings (D-072); H.264 and HEVC without B-frames can hide a lead-in and video with B-frames waits for a person to watch it in QuickTime Player (D-065); per-picture data is copied (D-073). What this adds, the rest of the table in exact-starts section 2: (1) a section with no start set, or one that begins on a keyframe, is copied as it is, and no other method is used there (D-040). (2) H.264 in MKV starts at the keyframe and says so, because common players decode the only lossless method for it wrongly (D-038 rules out a method players cannot play); the message suggests MP4 or MOV. (3) Any other video codec starts at the keyframe and says so, because no other method was tested. (4) Without FFmpeg's x265 encoder, or without MKVToolNix where re-compression needs it, the section starts at the keyframe and the message names the missing tool. (5) Where a method that was asked for, or is first in the chain, cannot be used, the next one is used and the Run Log says why, for each case (D-072, and from P13 the cases of a preferred lead-in for HEVC with B-frames and a preferred re-compression for H.264). (6) A failed check gives way to the next method for that section and is said (D-071, D-072).
**Rules out:** a start method not tested for that video and output; hiding a lead-in or re-compressing where a section already starts on a keyframe; re-compressing H.264 in MKV; putting every MP4 or MOV cut between keyframes through a lead-in by rule (D-050); a change of method that the Run Log does not say.
**Where:** `choose_start_method` in `src/exact_starts.py` (`preference_note` is the new reason for a preference that was not used); `join_start_choices` in `src/remux_helper.py`; design `docs/plans/exact-starts.md` section 2 and 4.11.
**Supersedes:** nothing.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)
