# D-072 · MP4 and MOV joins start HEVC sections by lossless re-compression first, then a hidden lead-in, then the keyframe

**Date:** 2026-12-01
**Status:** in force

**Question:** how does an MP4 or MOV join start a section between keyframes now that lossless re-compression works for it (package P11b), and what can the user change?
**Answer:** applied from D-050, D-047 and the owner's standing principles (a preference becomes a setting with the safe default), not asked. For HEVC, Automatic tries re-compression first, then a hidden lead-in, then the keyframe start. Re-compression is used for at most 250 pictures and about 2 GB of working room; beyond that, a lead-in. It does not hide pictures, so the hold on lead-ins for video with B-frames (notice K, #147) does not apply to it. It is also not used where its sound would stop a lead-in (a converted or silent track, sound that cannot be lined up) or MKVToolNix cannot append the sound (PCM, FLAC, Vorbis), or where pairing reorders tracks. The new file is checked with FFmpeg and with Apple's decoder against the source's own pictures; a failure gives way to the next method for that section, or for the whole join made again, and the Run Log says so. The user can choose, in Settings under Joining, Automatic, Prefer hidden lead-in, Prefer re-compression or Always start at a keyframe for MP4 and MOV, and Automatic or Always start at a keyframe for MKV; and, for one section, a method in the trim player. A missing value means Automatic. A method that cannot be used gives way to the next.
**Rules out:** an MP4 or MOV start that is not checked against the source's pictures with Apple's decoder where the helper is present; a setting that is not Automatic by default; silently using another method than the one asked for.
**Where:** `choose_start_method` in `src/exact_starts.py`; `give_way`, `start_preference`, `check_recompressions` and `build_join` in `src/remux_helper.py`; `check_runs` and `check_apple_runs` in `src/lead_in_checks.py`; `StartChoice` and the Start method menu in `src/TrimPlayer.swift`; `JoiningSettings` in `src/MacRemuxHelperApp.swift`; design `docs/plans/exact-starts.md`, "As built (P11b and P11c)".
**Supersedes:** nothing.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)

**Superseded in part by:** D-112
