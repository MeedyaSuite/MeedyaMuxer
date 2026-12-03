# D-071 · MKV joins start HEVC sections exactly by lossless re-compression

**Date:** 2026-12-01
**Status:** in force

**Question:** which MKV cuts between keyframes start exactly on the chosen frame now that lossless re-compression is switched on (packages P10 and P11), and what happens when one cannot be made or checked?
**Answer:** applied from D-038, D-040, D-047 and the owner's standing principles, not asked. An MKV join re-compresses the pictures from the chosen one to the next keyframe, without loss, for 8-bit and 10-bit 4:2:0 progressive HEVC where the section runs past that keyframe, tracks are not reordered by pairing, and FFmpeg with x265 and MKVToolNix are there. Until per-picture data can be copied (package P12), a section whose new pictures would lose anything starts at the keyframe: data on those pictures (such as HDR10+, captions or Dolby Vision), a second video layer, or HDR, 3D or display settings that the keyframe before sets inside the video. Dolby Vision waits for #74. A section whose pictures, packets or times fail their check starts at its keyframe; a later failure in a join with such a start makes the whole join again once with keyframe starts; a second failure publishes nothing. Each is said in the Run Log.
**Rules out:** publishing a section whose pictures differ from the source's; losing data on a re-compressed picture without saying so; having FFmpeg join a section that starts with re-compressed pictures; starting a section early without saying so.
**Where:** `choose_start_method` in `src/exact_starts.py`; `src/lossless.py`; `src/exact_sections.py`; `trim_join_clip`, `build_join`, `correct_join_timing` and `run_join_job` in `src/remux_helper.py`; `startMethod` in `src/TrimPlayer.swift`; design `docs/plans/exact-starts.md`, "As built (P10 and P11)".
**Supersedes:** nothing.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)
