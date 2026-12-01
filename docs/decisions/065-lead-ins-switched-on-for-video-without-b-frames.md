# D-065 · MP4 and MOV joins hide lead-in pictures for video without B-frames

**Date:** 2026-12-01
**Status:** in force

**Question:** which cuts between keyframes start exactly on the chosen frame now that hidden lead-ins are switched on for MP4 and MOV (package P08), and what happens when one cannot be made or checked?
**Answer:** applied from D-038, D-050, D-060 and the owner's standing principles, not asked. H.264 and HEVC video without B-frames (pictures stored out of the order they are shown) gets a hidden lead-in. Video with B-frames starts at the keyframe before, with a message: D-060 already said so for H.264, and the same is done for HEVC because Apple's video reader was measured stalling on HEVC lead-ins with B-frames too ([#147](https://github.com/MeedyaSuite/MacRemuxHelper/issues/147)), which is waiting for the owner. A section also starts at the keyframe when its sound cannot be lined up around hidden pictures, when the join converts sound or adds a silent track to that clip ([#149](https://github.com/MeedyaSuite/MacRemuxHelper/issues/149)), and for Dolby Vision. When anything about a join with a hidden lead-in fails or fails a check, the whole join is made again once with those sections at their keyframes, and says so; if that fails, nothing is saved.
**Rules out:** hiding pictures where a player is known to stall; publishing a file that failed a check; starting a section early without saying so.
**Where:** `choose_start_method` in `src/exact_starts.py`; `join_start_choices`, `lead_in_obstacle`, `trim_join_clip` and `run_join_job` in `src/remux_helper.py`; `src/lead_in_checks.py`; `src/apple_decode_check.swift`; design `docs/plans/exact-starts.md`, "As built (P08)".
**Supersedes:** nothing.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)

**Superseded in part by:** D-077
