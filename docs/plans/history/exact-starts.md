# Exact starts in Joining: design

Status, 1 December 2026: design for #65 (D-038, D-040, D-047). Corrected after an independent check (five serious faults measured at `2223594`; see "Corrections" below); the owner answered the open question (D-047). Step 2a (#45) redesigned after a re-check disproved its first fix (section 4.10, evidence E14). Built so far, none of it used by joins yet: the rules and cut plan of step 1 (`2581491`, `01296fc`), the edit-list writer of step 2 (`4d56419`, which 4.10 changes) and the lossless run of step 4 (`da7e7a8`). Step 2a-i (4.10.1 to 4.10.4 and the setup-data functions of 4.3.5) is built and used by joins (`f8655ca`, not reviewed); #107 records that 4.10.3 does not cover a start skip longer than one packet. Step 2a-ii (4.10.5) was built at `99d2a22` and failed for several cases (#111, #112, #113, and #107, #108 left open); 4.10.2 to 4.10.5 are redesigned after measuring those cases (E16, corrections 12 to 18 below) and the rework is package P04b of the run plan, built on 1 December 2026 and not reviewed. Found while building: the level 3 section-size rule for sound other than AAC is wrong and is not built (#121); three measured figures miss the targets of tests 5 and 8 (#122); a long late start of the first section is planned but refused by check 3a (#123). The order of all remaining work is in [run-plan.md](../run-plan.md). Experiment scripts it mentions were temporary. **P06 (the rest of step 1: join-check `starts`, forecast and guard) and P07 (`build_join`, fallback levels 1 and 2) were built on 1 December 2026, not reviewed.** **Redesigned again after review R2 (1 December 2026, E17, corrections 19 to 28):** MP4 and MOV joins move to the sound-led layout of section 4.12, which replaces the sound edits and level 3 of 4.10.5; the work is package P04c of the run plan. **Re-compression in MKV (packages P10 and P11, D-071) was built and switched on on 1 December 2026, not reviewed** ("As built (P10 and P11)"). **Re-compression in MP4 and MOV, the method chain and the settings (packages P11b and P11c, D-072) were built the same day, not reviewed** ("As built (P11b and P11c)"). **4.12 was built on 1 December 2026 (package P04c, decision D-060), not reviewed**; where the build differs is listed at the end of 4.12 ("As built"). **Hidden lead-ins were switched on for MP4 and MOV (packages P08 and P09, D-065) on 1 December 2026, not reviewed**, for video without B-frames only: see "As built (P08)" after 4.12.

Issue #65 · decisions D-002 (in part), D-036, D-038, D-040, D-042, D-043, D-044, D-046, D-047 · written 1 December 2026 for a builder on a cheaper model.

**Corrections after the independent check (1 December 2026).**

1. The lead-in check on FFmpeg's discarded packets is redefined (4.5.4, check 3). FFmpeg lists packets of the next section again, marked as discarded, so "exactly the lead-in is discarded" failed on every B-frame join.
2. Clips whose keyframes gain setup data (4.3.5) now have their own verification rule, and it says where it runs.
3. A fallback is designed for failures after the final append, and the FFmpeg joining path is barred for joins with a re-compressed start (4.4, 4.3.6).
4. Dolby Vision clips start at the keyframe until #74 is fixed. #45 (AAC clips failing to join into MP4 or MOV) is diagnosed and is a blocking step before lead-ins ship (section 5, step 2a).
5. The fallback stages into a new folder instead of the clip's existing one (4.4).

Smaller points are applied where they belong.

**Corrections after the re-check of step 2a (1 December 2026).** The candidate fix for #45 was disproved as written (comment on #45), and the redesign was measured again for this document (E14):

6. Step 2a is redesigned in section 4.10. It covers the extra sound packet kept before an AAC cut, setup data for HEVC parts that MKVToolNix appends (4.3.5 now applies to every such join, not only those with a re-compressed start), the priming and end-padding check that never fired and the rule it needs at each join point, and the sound drifting later at each join in MP4 and MOV, which edit lists now correct without re-encoding.
7. The edit-list writer of step 2 placed sound edits by the video clock. That is wrong whenever a section's sound has priming or padding, which is every AAC join, so 4.5.2 point 5 is replaced by 4.10.5.
8. The guard on the FFmpeg joining path (4.3.6) is no longer an assertion: `reordered` is worked out before the cuts with `align_join_tracks` on the original probes, and the guard raises `ExactJoinFailed`, which fallback level 2 catches.
9. `original_movies` is a deep copy (4.4, level 1). Fallback level 2 also covers the setup-data stage (4.4, level 2).
10. Step 2a's wording about fallback was wrong. A join that fails while exporting to MP4 or MOV stops: level 3 covers only the edit-list step after the export (section 5).

**Change after the owner's D-050 (1 December 2026).**

11. A hidden lead-in is no longer the fixed method for MP4 and MOV. Lossless re-compression in one `hvc1` sample description, with the run's setup data in-band, was exact in every decoder tested, VLC 3 included (E15). Section 4.11 chooses between the methods for each cut, adds a setting and a per-section override, says what each choice means for players, and extends the fallback chain. Section 3 point 1 is replaced, and section 2 gains the re-compression row for MP4 and MOV.

**Corrections after P04 was built (1 December 2026, E16).** The build at `99d2a22` followed 4.10.5 as written, and the design itself was wrong in these places:

12. **No empty edit inside a sound track.** FFmpeg 9.0.2 does not play an empty edit inside a track as silence. It plays the track's media from its very start for the length of the gap: one packet for a 4 ms gap, and the first 0.19 s of the file for a 181 ms gap (E16 c). Check 3, as the builder read it, refused those files correctly (#111). Short gaps are now filled from the sections' own coded sound, and a gap that cannot be filled goes to level 3 (4.10.5).
13. **Every later sound edit starts on a whole sound packet.** FFmpeg starts each edit after the first on a whole packet. An edit that starts inside a packet puts FFmpeg's sound early by the part skipped: 2.7 ms and 20.7 ms on trimmed sections, and 20 ms on whole clips with Apple-encoded AAC (start skip 2112), which `99d2a22` publishes (E16 d). The switch from one section's sound to the next therefore moves to a packet boundary at or before the later section's first picture. Sound and pictures stay in step everywhere; at a join between trimmed sections the next section's sound may begin up to one sound frame (about 23 ms) before its first picture (4.10.5).
14. **Trimmed sections keep more sound for MP4 and MOV** (4.10.3): enough packets before the cut for one packet of decoder start-up plus the packet that holds the cut, and every packet that starts before the section's last picture ends. This also settles #107 for MP4 and MOV. For MKV, the first section keeps as many packets as its start skip needs (#107), and later sections keep one, as now.
15. **The level 3 drift is read from the plain export's own tables**, not estimated. The old formula (end padding plus dropped priming) was about three times too large (#113 point 2) and refused joins whose plain export is within 8 ms (E16 e).
16. **A section's last sound packet may come back from MKVToolNix one full frame long** when the part stored it shorter, which is how FFmpeg marks end padding in MKV. This lets whole MKV clips with AAC join with MKVToolNix and export to MP4 (#108, 4.10.2).
17. **SEI copied from the setup data is removed at export** when no packet of any source carries SEI of its own (#112, 4.10.5).
18. **Edits are written only when every sound track is AAC.** Other sound (AC-3, PCM and the rest) goes straight to level 3, whose measured drift decides (E16 f).

**Corrections after review R2 (1 December 2026, E17).** R2 found FFmpeg-based players showing each later section's pictures 17 to 139 ms late against its sound, while notice J and the guide said they stay in step, and no check compared sound with the times FFmpeg shows pictures. It also found several sound formats refused that need not be. Measured again on generated clips, with a sample-level writer so that every layout could be tried on the same packets (E17):

19. **The cause of the late pictures is the video's decode times, not edit lists as such.** FFmpeg's MP4 reader presents edit k at `T_k + (m_k − d_k) − (m_0 − d_0)`, where `m` is the edit's media time and `d` the decode time of the first packet in decode order that is shown inside the edit. The app's export comes from MKV, where FFmpeg rebuilds decode times, and each later section gets a different decode delay. The formula predicted R2's lateness to 1 ms on the app's own files (21, 48 and 41 ms), and rebuilding only the video decode times put FFmpeg's sections exactly on time with AVFoundation unchanged (E17 a, b).
20. **The decode-delay rule** (4.12): decode times are rebuilt so that `m_k − d_k` is the same for every edit. With it, **hidden lead-ins are exact in FFmpeg as well as AVFoundation, with B-frames**, H.264 and HEVC (E17 c). Section 6's limit "FFmpeg-based players show lead-in joins one picture late" is withdrawn.
21. **Sound is no longer cut at join points.** Each sound track plays as one run with a single edit; each section's pictures are placed where their own sound plays, and the last picture of the section before is held over the end padding and start-up sound in between (the same thing MKVToolNix does in MKV, E14 b). In step to within 0.05 ms in AVFoundation, FFmpeg by timestamps **and FFmpeg as one run**, for every sound codec measured: AAC from FFmpeg and Apple, AC-3, E-AC-3, PCM and MP3 (E17 d). This replaces the aligned sound edits and level 3 of 4.10.5 (D-053 to D-055), and notice J in most joins. The cost is the hold: 0 to 76 ms at each join in the cases measured.
22. **Aligned sound edits damage the first sound frame after a trimmed join in FFmpeg** (E17 e): FFmpeg starts the later edit on a packet decoded after the previous section's last packet, so about 23 ms of sound comes out wrong (a test burst at 6 ms lost half its level in every HEVC trimmed join). AVFoundation pre-rolls correctly. The sound-led layout plays the start-up packets during the hold, so nothing is damaged.
23. **Two or more sound tracks of different lengths** (an AAC and an AC-3 track, E17 f): the pictures follow the shortest track's run; a longer AAC track gets the per-section edits of 4.10.5. Measured in step in AVFoundation and by timestamps; only a one-run player hears that longer track drift, so notice J survives for that case only.
24. **AAC's `roll` sample group must cover every packet after any rewrite.** Without it AVFoundation played the sound 44.0 ms (2112 samples) early (E17 g). FFmpeg's export writes it; the 4.12 writer keeps it and check 1 confirms it.
25. **AVFoundation's reader sometimes stalls on H.264 with B-frames and a hidden lead-in** (E17 h): 12 stalls in 99 decodes of such files, whatever the decode times, and none in 74 decodes of HEVC lead-ins, H.264 lead-ins without B-frames, and B-frame joins without hidden pictures. A byte-identical copy can decode one time and stall the next. Whether QuickTime Player freezes at such a join is not known. Until a person has checked (run plan section 6), Automatic gives these cuts a keyframe start with notice K (4.11, section 2).
26. **MP3 needs three packets before a cut**, not two: with two, FFmpeg decodes the first 24 ms after the cut wrongly (MP3's bit reservoir). With three, every burst is right (E17 i). AVFoundation found no sound track at all in FFmpeg-written MP4 files with MP3, the sources included, so Apple could not be measured for MP3.
27. **The staging before MKVToolNix (4.10.4) applies to every codec that declares a start skip, not only AAC.** A builder found that limiting it to AAC breaks whole AC-3 joins and does not cure MP3 (#129). 4.10.3's extra packets before a cut are a separate rule.
28. **#129 (MP3 joins end in "start offset changed")**: with 4.12 the sound's start in MP4 and MOV is taken from the sources' own facts, not from marks that survive MKV, so the export's start-offset check is not applied to sound tracks of MP4 and MOV joins (4.12), and MP3 joins are supported. D-055's refusal of MP3, PCM and E-AC-3 with two or more sections ends.

**Step 1 changes in meaning in two places only**, both additions:

- `choose_start_method` gains two conditions that lead to a keyframe start: Dolby Vision (notice F), and track pairing that reorders tracks (notice G; MKV only).
- Every message reports the method actually used. While only step 1 is built, every start is a keyframe start, so no message may promise an exact start.

**The feature.** A trimmed section in Joining starts on exactly the frame the user chose. Nothing loses quality, and nothing except the pictures before the next keyframe is ever re-encoded.

**The result in one paragraph** (as first designed; since D-050 and E15, MP4 and MOV choose between lossless re-compression and a hidden lead-in for each cut, preferring re-compression for HEVC where it can be used; see 4.11). Every cut that starts on a keyframe is copied, as it is today. When the output is **MP4 or MOV**, a start that is not on a keyframe uses a **hidden lead-in**. The section is still copied from the keyframe before the chosen frame, and edit lists on the video and sound tracks tell players to skip the pictures before the chosen frame. When the output is **MKV** and the video is **HEVC**, the app uses **lossless re-compression**: the pictures from the chosen frame up to the next keyframe are encoded again with x265 in lossless mode, and their HDR10+, Dolby Vision and other per-picture data is copied over byte for byte. Every other case starts at the keyframe before the chosen frame, as today, and the user is told why and what to choose instead. If any check fails while the job runs, that clip falls back to the keyframe start, is checked again, and the user is told. A wrong file is never published.

Everything below was measured on this Mac on 1 December 2026: Apple M5 Max, macOS 27.2, FFmpeg 9.0.2 (with libx265), x265 4.3, MKVToolNix 103.0, GPAC 26.07, VLC 3.0.24, IINA's libmpv and Apple's AVFoundation. The scripts are in the scratch folder `exact/` beside this file. The commands that matter are copied into section 9, because the scratch folder can be cleared.

---

## 1. Evidence

The checks compare decoded pictures against the source's own pictures, by MD5 or SHA-256 of every picture (FFmpeg `framemd5`, and an AVFoundation reader that hashes each pixel buffer). Players that cannot be read directly (VLC, IINA's mpv) wrote every picture they showed to PNG, and each PNG was matched to the nearest source picture. That makes the VLC and mpv checks sequence checks: they tell which picture was shown, not whether it was bit-exact. Sound sync was measured with a 10 ms click every second against a white flash every 25th picture.

| # | What was tested | Result |
|---|---|---|
| E1 | HEVC 8-bit, real 4K excerpts, no B-frames. Lossless run in **MP4 with one sample description per parameter set** (all `hvc1`; the idea that had not been tested) | Apple: 205/205 pictures identical, seeking fine at every seam. FFmpeg software and VideoToolbox: identical. IINA mpv: every picture in order. **VLC 3**: restarts its decoder at every change of description and **loses the picture before the seam and the whole re-compressed run**. In E5 that was 13 and 37 pictures. |
| E2 | Both parameter-set families in **one** description, with the lossless ones renumbered (my own ID rewriter, `hevcids.py`) | Apple identical; FFmpeg software identical. **FFmpeg + VideoToolbox decodes chroma wrongly** (luma exact; chroma off by up to 10 on about 27% of samples) for the whole MP4, and in MKV from the seam on. IINA's hardware decoding uses that path. **Rejected.** |
| E3 | `hev1` with parameter sets changed in-band (earlier experiment) | Apple cannot decode the seam. **Rejected for MP4.** |
| E4 | **MKV lossless re-compression**, synthetic HEVC 8-bit, open GOP (CRA + RASL), 3 B-frames, AAC; 3 sections, 2 exact starts | FFmpeg software and VideoToolbox: 600/600 identical. Sync within 0.4 ms (after the timing fix in 4.3.6). 13 exact seeks all right, including inside the re-compressed runs and on the first copied keyframe. IINA mpv software and hardware: all pictures in order. VLC software: 600/600 in order. VLC hardware: the same small jitter it shows on untouched content. |
| E5 | E4 exported to MP4 with one description per run (original sample entry cloned, only `hvcC` swapped) | Apple, FFmpeg software and VideoToolbox identical; seeking fine. VLC 3 lost both re-compressed runs. **This is why MP4 does not use re-compression.** |
| E6 | **Hidden lead-in MP4**, H.264 High, 3 B-frames, AAC; 3 sections, edit lists on video and sound | Apple: 250/250 identical, even picture timing, **sound sample-exact (0.0 ms)**, seeking exact at the seams. FFmpeg: right pictures in the right order, but with B-frames each later section starts one picture late (a 40 ms hold) and sound snaps to whole AAC packets (8–21 ms early), so the sync error is up to about 60 ms. Without B-frames (exp2 HEVC) FFmpeg's timing is even. IINA mpv software and hardware: every picture in order. VLC software: honours the edits but shows **one hidden picture** (the one before the chosen frame) at each seam and drops the last picture. VLC hardware (its default on a Mac): briefly flashes 2–3 hidden pictures and skips a few chosen ones at each seam. **MOV: the same as MP4** in Apple and FFmpeg. |
| E7 | E6 with chapters and a `tx3g` subtitle track also given edit lists | FFmpeg turned 3 chapters into 5, and moved subtitles by up to the length of the subtitle sample that the edit fell inside. **So text and chapter tracks are re-timed, not edited.** |
| E8 | **10-bit HDR10 + Dolby Vision 8.1** (a different RPU on every picture) **+ HDR10+** (a different SEI on every picture), B-frames, open GOP | Lossless Main 10 re-compression. The RPU and HDR10+ bytes on every displayed picture are **identical to the source** in MKV and in MP4. Pictures identical in FFmpeg software, FFmpeg VideoToolbox and Apple (10-bit). Dolby Vision configuration, BT.2020/PQ signalling and the colour boxes were kept. |
| E9 | **Orientation**: rotate 90° plus mirror (display matrix) | Kept through the MKV re-compressed section and the joined MKV, through the two-description MP4, and through the edit-list writer, which leaves the `tkhd` matrix alone. Pictures stay identical. Two traps: decoding for re-compression **must use `-noautorotate`** (without it the pictures come out turned, which was tested), and an MKV section whose first part has no orientation loses it unless the section's track header comes from the source (4.3.4). |
| E10 | **H.264 lossless** run in MKV (needs the High 4:4:4 Predictive profile) | FFmpeg software decodes the re-compressed pictures **wrongly**, and so do IINA software and VLC software. **Rejected.** |
| E11 | Tool behaviour that the design depends on | x265 lossless with `keyint=1` switches to the Main Intra profile (a range-extensions profile); IDR + P frames with a large `keyint` stay on Main or Main 10. x265 refuses a level in lossless mode and signals level 8.5. libx265 lossless at 2792×2160 runs at about 12 / 5 / 2.7 pictures a second with `ultrafast` / `veryfast` / `medium`, at 23% / 20% / 18% of the raw picture size. FFmpeg's libx265 carries the colour signalling over from the decoded pictures by itself. MKVToolNix 103 has three behaviours that matter, described in 4.3. The FFmpeg concat demuxer scrambles B-frame timestamps from MKV parts. |
| E13 | Checks for the corrections (1 December, after the independent check) | (a) With edit lists, FFmpeg lists 401 video packets for 300 stored ones (151 marked discarded). The packets it does **not** discard, counted with repeats, equal exactly the 250 planned visible pictures, and no hidden picture is left undiscarded (on `syn/leadin.mp4`). (b) #45 reproduced with the worker on two generated H.264 + AAC MP4 clips: "Track 2 start offset changed from 0.021000 to 0.000000". Cause: MKVToolNix, when it reads an MP4 AAC track, turns the 1024 priming samples (first packet at −21 ms, marked to be skipped) into an audible packet at 0 and starts the video 21 ms late. FFmpeg's MKV copy keeps the priming as a packet at −21 ms with "skip 1024 samples", and MKVToolNix appending two such FFmpeg-made MKVs gives both tracks a start of 0. (c) Keyframes without in-band setup data can be counted without reading packet data: `-bsf:v 'noise=drop=not(key)'` against `'noise=drop=not(key),filter_units=pass_types=33'` in `-f framehash` (an FFmpeg-made MP4 of x265 output: 6 keyframes, 0 with SPS). |
| E14 | **Joins with AAC sound or HEVC from MP4 and MOV (#45, re-check and redesign, 1 December 2026).** The app's own `run_join_job` (code at `2d8c902`), driven on generated clips: H.264 30 fps + AAC 48 kHz (1024 priming, 512 end padding) and HEVC 23.976 fps + AAC 44.1 kHz (1024 priming, 752 end padding), 4 s each, closed GOP with B-frames, MP4 and MOV; four whole clips, and three trimmed sections. Pictures compared by decoded hashes; sound placed by matching decoded samples against each source. Apple: AVAssetReader (`tools/appledump.swift`, 9.8). | (a) FFprobe 9.0.2 prints priming and end padding as `side_datum/skip_samples:skip_samples` and `side_datum/skip_samples:discard_padding`. `scan_join_packets` reads `skip_samples` and `discard_padding`, which never appear, so the check compares 0 with 0. Read correctly, every join of two AAC clips fails it. (b) Joined MKV (MKVToolNix): each later clip's priming packet is kept **without** its skip mark, and the clip's pictures start 21 ms (23 ms at 44.1 kHz) after the previous ones end. End padding is kept. Sound in step within 2 ms in every section, decoded either as one run or by timestamps. (c) Trimmed sections without an extra packet lose 21 ms of real sound, and export to MP4 fails ("start offset changed from 0.024 to 0.003"). Keeping the one packet before the first kept sound packet gives sync within 0.7 ms and MP4 and MOV exports pass (H.264 and HEVC). (d) HEVC with setup data only in `hvcC`: MKVToolNix writes setup data into keyframes, the packet check fails, and the FFmpeg path's MKV then fails the export. Staging each part with `hevc_mp4toannexb` first makes the join verify. (e) Joined `hvc1` MP4 and MOV with VPS, SPS and PPS in all 16 keyframes: AVFoundation decodes every picture identical to its own decode of the sources. With those units removed at export: also identical. (f) MP4 and MOV (four whole clips): sound later by 0.3, 11.3, 23.3, 34.3 ms (48 kHz) and 0.2, 17.5, 34.8, 51.0 ms (44.1 kHz), the same in FFmpeg and AVFoundation. Cause: MP4 holds sound as one run, so each clip's end padding is played. The exported sound sample table also carries MKV's millisecond rounding (1008 and 1056 instead of 1024), and its first edit starts at 1008, not 1024 (F18, #92). (g) **Fix, without re-encoding:** sound sample durations rewritten to the true 1024, then one edit per section on video and sound (4.10.5). AVFoundation: sections start at exactly 4.000, 8.000 and 12.000 s; sound lag **0 samples** at 48 kHz and 1–2 samples at 44.1 kHz (rounding), MP4 and MOV. An empty sound edit of 10 ms inside the file plays exact silence and later sections stay in step. Movie timescale set to the video's (16000, including 23.976 fps): accepted by AVFoundation. FFmpeg: pictures in order; sound no longer plays the priming, but still plays each section's padded last packet whole, so it drifts about 10.7 ms later per join (measured −10, +1, +11 ms against FFmpeg's own picture times, which run about one picture late per join as in E6). Without edits every player has the larger drift of (f). |
| E15 | **Lossless re-compression in MP4 and MOV, revisited after the owner's D-050** (1 December 2026). The section was built as in 4.3.4: source `hevc-1.mp4` (320×240, 23.976 fps, B-frames), chosen frame 10, next keyframe 24. 14 pictures were re-compressed by libx265 (lossless, IDR then P, Main profile, `repeat-headers=1`, so x265's own VPS, SPS and PPS travel inside the run). The tail from the keyframe was given the source's setup data in-band (`hevc_mp4toannexb`). The parts were appended with MKVToolNix after a whole clip (`hevc-2.mp4`, its setup data in-band), and the result copied into MP4 and MOV as **`hvc1` with one sample description** (the source's `hvcC`). Tests are only on this small 8-bit synthetic clip. | **Every decoder tested shows exactly the source pictures:** FFmpeg software (182/182 identical), FFmpeg with VideoToolbox forced (`-hwaccel_output_format videotoolbox_vld`, 182/182), and AVFoundation (182/182, MP4 and MOV). AVFoundation's exact seeks inside the run, onto the keyframe after it and later are all correct. **VLC 3.0.24 software decoding:** every picture in order, with no decoder restart. That fixes the fault that ruled out MP4 re-compression in E1 and E5, where each change of sample description restarted VLC's decoder. MOV showed one repeated picture at the join. **VLC hardware decoding:** the same small jitter it shows on the untouched sources. With the `hvcC` completeness marks cleared (the app's existing `hevc_setup_without_completeness`): still identical in AVFoundation and VideoToolbox. The **same file labelled `hev1`: AVFoundation "Cannot Decode"**, so E3's failure was the `hev1` label, not the in-band change. Also measured: x265's lossless SPS differed from the source's only in level (8.5), picture buffering and the aspect-ratio VUI. Lossless all-intra (the Main Intra profile of E11) and IDR + P runs both decode identically with VideoToolbox forced, so E2's chroma fault was not caused by the profile; E2 itself was not re-investigated, because this layout needs no renumbering. x265 has no option to choose parameter-set IDs. Not tested: 10-bit and HDR in this layout (E8 tested them with separate descriptions), 4K speed, QuickTime Player's window, TVs, and H.264. H.264 stays ruled out for re-compression by E10, whatever the container. |
| E16 | **Sound at join points in MP4 and MOV, re-measured after P04 (1 December 2026).** The app's own `run_join_job` at `99d2a22`, driven on generated clips as in E14 (4 whole clips, or 3 sections cut at 1 to 3 s), with the unedited export and the section facts kept; edits then written by candidate planners with `mp4_edits.apply_edits` and `new_index`. Variants: AAC from FFmpeg (start skip 1024) and from Apple's encoder (`aac_at`, skip 2112); H.264 30 fps + 48 kHz in MP4, HEVC 23.976 fps + 44.1 kHz in MOV; MKV sources written by FFmpeg; one clip whose sound stops 0.2 s early; AC-3. Measured per section at 3 ms, 30 ms, 0.5 s, 1 s and near the end: **Apple** (AVAssetReader, sound placed by its times), **FFmpeg by time** (`aresample=async`, as players that follow timestamps), **FFmpeg as one run** (all decoded sound end to end). Lags in ms, later is positive. | (a) **`99d2a22` as built.** H.264 whole: published; Apple 0.00, by time 0.00, one run +10.7 per join. HEVC whole and every 3-section trim: refused (notice I). Apple-AAC H.264 whole: **published with sound 20.0 ms early in FFmpeg by time** in sections 2 to 4 (unedited: 0 to −1.2). AC-3 trims: published, by time −26.7 ms. (b) **Unedited exports** (Apple; one run is the same): H.264 whole +0.3, 11.3, 23.3, 34.3; HEVC whole +0.2, 17.4, 34.6, 50.9; H.264 trims −0.7, −3.0, −6.3; HEVC trims −0.7, −20.8, −40.8; Apple-AAC whole 0, 20.7, 40.3, 61.0. By time all within 1.2 ms. (c) **FFmpeg and an empty edit inside a track:** it presents media from the start of the track for the gap: the track's first packet for each 4 ms gap (#111), 9 packets (the opening 0.19 s of section 1) for a 181 ms gap. Apple plays silence. (d) **An edit that starts inside a packet:** FFmpeg drops that packet and starts the edit with the next one, so by time it is early by the part dropped (2.7 ms H.264 trims, 20.7 ms HEVC trims, 20.0 ms Apple-AAC whole). Its first edit is exact (it uses the skip). (e) **Drift from the plain export's own tables** (4.10.5 level 3) equals the unedited measurements within 0.35 ms on 8 joins: the five of (b), the MKV sources of (g), and whole and trimmed AC-3 (Apple reads AC-3 5.33 ms earlier than FFmpeg even in the source, so that constant is left out). For the short-sound clip it gives −148.7 ms from section 3 on. The old estimate gave 96, 121, 43 and 47 ms for the four E14 joins. (f) **The aligned design** (4.10.3 and 4.10.5 as now written): Apple within 0.05, by time within 0.02, in every AAC case: H.264 and HEVC, whole and trimmed, FFmpeg and Apple AAC, MP4 and MKV sources. One run: +10.7, +13.1, +5.3 and +18.1 ms per join (H.264 whole, HEVC whole, H.264 trims, HEVC trims), +10.7 for Apple-AAC whole. FFmpeg's packet listing: every packet inside an edit played, none outside. The switch comes 18.7 ms (H.264 trims) and 2.5 ms (HEVC trims) before the picture; Apple plays the next clip's own sound from before its cut there, sample for sample. With AC-3, edits made Apple worse than none, so AC-3 is not edited. (g) **MKV sources** (#108): MKVToolNix lengthens each clip's last sound packet from 11 to 22 ms, which the join check refused. Allowed as in 4.10.2, the join verifies, exports, and lines up (Apple and by time +0.31 to +0.33 ms throughout, the millisecond rounding of the MKV source's own times; one run +10.7 ms per join, where the plain export was within 2.3 ms because MKVToolNix holds the picture while the end padding and start-up sound play). (h) **#107 in MKV**, Apple-AAC trims: one packet kept before the cut loses about 20 ms at section 1's start; three packets (`ceil(2112 / 1024)`) give the source's sound from 0.5 ms. (i) **#112**: x265 clips hold their SEI (2323 bytes) only in `hvcC`, none in packets. Exported with `filter_units=remove_types=32\|33\|34\|39`, all 384 video packets equal the sources' own, `hvcC` keeps its SEI, and Apple decodes all 384 pictures identically. (j) **Staging a trimmed HEVC part with setup data** (`add_inband_setup`) must keep its timestamps (`-copyts`): with two packets of sound before the cut, FFmpeg otherwise moved the whole part 26 ms and the check refused it. |
| E17 | **Layouts for MP4 and MOV joins, after review R2 (1 December 2026).** A sample-level writer (scratch `layout/scripts/mp4lab.py`) built joins of three generated 4 s clips from the sources' own packets, nothing re-encoded, in several timing layouts; the same packets in every layout. Clips: 320×180, closed GOP of one second; H.264 30 fps with 3 B-frames and without; HEVC 23.976 fps with 3 B-frames and without; sound 48 kHz (44.1 kHz with HEVC) as FFmpeg AAC, Apple AAC (`aac_at`), AC-3, E-AC-3, MP3, PCM (MOV); also AAC + AC-3 in one clip, and sound 0.2 s shorter than the pictures. Sound is a 1 ms 4 kHz burst every 250 ms, its level giving the burst's number, so positions are read directly (to one sample). Sections: whole clips; trimmed 1 s to 3 s at keyframes; lead-ins (chosen frame 11 pictures after a keyframe, in all sections or in sections 2 and 3 after a whole first section). Measured per section: the time of its first picture and the sound lag of every burst, in **AVFoundation** (`tools/applecheck.swift`, sound placed by its times), **FFmpeg by timestamps** (picture `pts` and `best_effort_timestamp`, both; sound with `aresample=async`) and **FFmpeg as one run** (all decoded sound end to end). Positive lag is late. | (a) **Cause of R2's late pictures.** FFmpeg's `mov_fix_index` gives the first packet in decode order shown inside edit k the decode time `T_k`, and later subtracts the first edit's offset, so edit k appears at `T_k + (m_k − d_k) − (m_0 − d_0)`. On R2's own files the formula predicts 21/20 ms (whole H.264), 48/49 ms (trimmed H.264) and 41/41 ms (trimmed HEVC) late; FFmpeg measured 21/20, 48/49 and 41/41 ms. The app's export carries a different decode delay in each later section (1408 against 1072 ticks of 1/16000 s in the whole H.264 join) because FFmpeg rebuilds decode times from MKV. A clean join given the same 21 ms extra delay in section 2 reproduced it: FFmpeg +21.0 ms, AVFoundation 0. (b) **Rebuilding only the video decode times** of R2's three files (4.12, decode-delay rule): FFmpeg shows sections at 4.000/8.000, 2.000/4.000 and 2.002/4.004 s, exactly the plan; AVFoundation's pictures and times identical to before. (c) **Lead-ins with the decode-delay rule:** FFmpeg (both timestamp kinds) and AVFoundation within 0.05 ms of the plan, no hidden picture shown, for H.264 with and without B-frames and HEVC with and without B-frames. With the sources' own decode times, lead-in sections after a whole section were 66.7 ms (two pictures) late in FFmpeg. (d) **Sound-led layout** (4.12): every case within ±0.05 ms in all three readings: H.264 with and without B-frames, HEVC (MOV and MP4), FFmpeg and Apple AAC, AC-3 (MP4 and MOV), E-AC-3, PCM in MOV, MP3 (FFmpeg only), whole, trimmed, lead-ins. Holds at each join: 32 ms (FFmpeg AAC 48 kHz, whole), 36 ms (44.1 kHz whole), 75 ms (Apple AAC whole), 0 ms (AC-3, E-AC-3, PCM whole), 44 to 69 ms (trims), 48 ms (AC-3 and E-AC-3 trims), 64 ms (MP3 trims with three packets), 31 to 76 ms (lead-ins). The 0.2 s short-sound clip is refused (160 ms short after the hold). (e) **Aligned per-section sound edits (4.10.5) with the decode-delay rule:** AVFoundation and FFmpeg by timestamps 0.0 ms; one run +10.7 ms per join (H.264 whole), +13.1 (HEVC whole), +5.3 (H.264 trims), +21.1 (HEVC trims); and in every HEVC trimmed join FFmpeg decodes the first sound frame after the join from the previous section's decoder state (the burst 6 ms in had half its level), AVFoundation not. (f) **AAC + AC-3 in each clip:** whole clips: pictures follow AC-3 (shorter run, 4.000 s), AAC gets per-section edits; AVFoundation and by timestamps 0.0, one run of the AAC track +21.3 ms at the second join. Trims: both tracks' runs are equal (2.048 s), both play as one run, everything 0.0. (g) Without the AAC `roll` sample group (`sgpd`/`sbgp`), AVFoundation played one rewritten clip's sound 44.0 ms early. (h) **AVFoundation reader stalls**, decoding to 8-bit 4:2:0 with a 10 to 60 s limit: H.264 with B-frames and hidden lead-in pictures stalled in 12 of 99 decodes (inside `copyNextSampleBuffer`, video converter waiting), with the decode-delay rule, with the sources' own decode times, and in both sound layouts; byte-identical copies stalled on some runs and not others. No stall in 74 decodes of HEVC lead-ins (26), H.264 lead-ins without B-frames (18) and B-frame joins without hidden pictures (30). (i) MP3 trims with two packets kept before the cut: FFmpeg decodes the first 24 ms after each cut wrongly, section 1 included; with three, all right. AVFoundation lists no sound track in these FFmpeg-written MP4 files with MP3, sources included. Not tested: QuickTime Player's window, IINA, mpv, VLC (no sound may be played here), real recordings, more than three sections, Opus, ALAC, FLAC. |
| E12 | Correction to an earlier record | "VLC 3.0.24 shows all 28 hidden lead-in pictures" (PROJECT_PLAN, exact-starts section) did not reproduce. VLC renumbers its picture files when its decoder restarts, which spoils a plain capture. With a capture that survives the renumbering, the results are those in E6. |

**Not tested** (the design covers these by checking at run time, by falling back to a keyframe start, or both):

- QuickTime Player's own window (AVFoundation was tested instead), Infuse, Plex, TVs and streaming boxes.
- Interlaced HEVC; 12-bit, 4:2:2 or 4:4:4 HEVC; Dolby Vision profiles 5, 7 and 8.4; HLG.
- Audio other than AAC with edit lists.
- MPEG-2, AV1 and VP9.
- More than 3 sections.
- Clips over a minute long.

---

## 2. Decision table (applied for each clip's start)

The worker decides, in `choose_start_method` (4.1). The player shows the same answer from a small Swift copy of the same rules (4.6), and the worker's answer wins if they ever differ.

| Output | Video and cut | Method | Why (evidence) |
|---|---|---|---|
| any | No start set, or the chosen frame is a keyframe | **Copy** (today) | D-040 |
| any | Dolby Vision (the source has a Dolby Vision configuration record, or NAL type 62 or 63 in its first group of pictures) | **Keyframe start**, with notice F, **until #74 is fixed** (Dolby Vision joins into MOV are refused, and clips with real RPU data fail the joined-MKV check). When #74 is closed, remove this row: the rows below then apply, and E8 shows that the metadata copy works. | #74 |
| MKV | Track pairing reorders tracks (`reordered` in `run_join_job`), so the join would use FFmpeg's joining, which scrambles B-frame MKV parts | **Keyframe start**, with notice G | 4.3.6 |
| MP4, MOV | **HEVC** that meets the MKV re-compression conditions in the MKV row below (8 or 10-bit 4:2:0, progressive, single-layer, the section reaches the next keyframe, tools present, not Dolby Vision until #74); chosen frame not a keyframe; the run is within the limits of 4.11 | **Lossless re-compression**, in one `hvc1` sample description with the run's setup data in-band (4.11). This is the Automatic choice; the setting or the section's own choice can make it a lead-in instead. | E15: exact in AVFoundation, FFmpeg (software and VideoToolbox) and VLC 3 software. A lead-in is exact in AVFoundation and FFmpeg (E17 c) but shows a hidden picture in VLC (E6). D-038, D-050. |
| MP4, MOV | **H.264 with B-frames** (the video's `ctts` table holds more than one value, or FFmpeg reports `has_b_frames` above 0); chosen frame not a keyframe | **Keyframe start**, with notice K, **until a person has played such joins in QuickTime Player** (run plan section 6). Then remove this row, and the lead-in row below applies. The setting "Prefer hidden lead-in" and the section's own menu may still choose a lead-in; the menu shows notice K's caution beside it. | E17 h: AVFoundation's reader stalled in 12 of 99 decodes of such joins. |
| MP4, MOV | H.264 without B-frames; or HEVC that cannot be re-compressed or exceeds the limits; any profile, bit depth or HDR (not Dolby Vision, see above); chosen frame not a keyframe | **Hidden lead-in**. The section is copied from the keyframe before the chosen frame, as today. The video gets one edit per section under the decode-delay rule, and sound plays as one run (4.12); subtitles and chapters are re-timed. | E6, E7, E9, E17 c. Exact in AVFoundation and in FFmpeg-based players since the decode-delay rule. VLC 3 reads MP4 with its own code: about one hidden picture at each join (E6, not re-measured). H.264 cannot be re-compressed in a way common decoders show correctly (E10). Packets are never changed, so D-044 is met. |
| MP4, MOV | Any other codec | **Keyframe start**, with notice A | Not tested |
| MKV | HEVC, 8 or 10-bit 4:2:0, progressive, single-layer (SDR, HDR10, HLG, HDR10+; Dolby Vision 5 or 8.x once #74 is fixed); chosen frame not a keyframe; the section reaches the next keyframe | **Lossless re-compression** of the pictures from the chosen frame up to, but not including, the next keyframe | E4, E8, E9. An MKV cannot hold a hidden lead-in. |
| MKV | HEVC with a Dolby Vision enhancement layer (NAL type 63 anywhere in the group of pictures), 12-bit, 4:2:2, 4:4:4 or interlaced; or the section ends before the next keyframe | **Keyframe start**, with notice B | Untested, or would break the enhancement layer (4.3.3) |
| MKV | H.264 | **Keyframe start**, with notice C | E10 |
| MKV | Any other codec | **Keyframe start**, with notice A | Not tested |
| any | Tools missing: FFmpeg without the `libx265` encoder, or MKVToolNix missing (MKV re-compression only) | **Keyframe start**, with notice D | — |
| any | A check fails while the job runs (section 5) | That clip falls back to the next method in its chain and is checked again, with notice E. **MP4 and MOV:** re-compression, then hidden lead-in, then keyframe start. **MKV:** re-compression, then keyframe start. | Owner: never publish a wrong file |

**Notices.** These go to the trim player, the join check and the run log, in plain words.

- **A:** "Frame N is not a keyframe. Exact starts are available for H.264 and HEVC video, so this section starts M frame(s) early, at keyframe K."
- **B:** "Frame N is not a keyframe, and this video (reason) cannot be started exactly in MKV yet. It starts M frame(s) early. Choose MP4 or MOV for an exact start." The reasons are: "has a Dolby Vision enhancement layer", "is 12-bit", "uses 4:2:2 or 4:4:4 colour", "is interlaced", "ends before its next keyframe".
- **C:** "Frame N is not a keyframe. An exact H.264 start in MKV would need a kind of H.264 that common players decode wrongly. This section starts M frame(s) early. Choose MP4 or MOV for an exact start."
- **D:** "An exact start in MKV needs FFmpeg with the x265 encoder and MKVToolNix. Use Set Up Tools, or choose MP4 or MOV."
- **E:** "Clip 2 (name): the exact start could not be checked (reason), so it starts M frame(s) early, at keyframe K. The rest of the join was checked as usual."
- **F:** "Frame N is not a keyframe. Exact starts for Dolby Vision video wait for a fix to how Dolby Vision clips are joined (#74), so this section starts M frame(s) early, at keyframe K."
- **G:** "Frame N is not a keyframe. These clips' tracks have to be paired in a different order, and that kind of MKV join cannot carry an exact start. This section starts M frame(s) early. Choose MP4 or MOV for an exact start."
- **H** (added by 4.10): **withdrawn by 4.12**, which never publishes a plain export with drift.
- **I** (added by 4.10, reworded by 4.12): "Joining into MP4 or MOV would put the sound out of step, because (reason). Choose MKV, which keeps it in step. Nothing was saved." The reason is in plain words, for example "the sound of clip 2 (name) stops 160 ms before its pictures do", "clip 3 has FLAC sound, which this app cannot yet line up in MP4 or MOV", or the failed check in words.
- **J** (added by 4.10, narrowed by 4.12; join check and log, information only): "In this join the (codec) sound track runs longer than the others, so it is lined up with edit lists. Apple's players, and players that follow the file's timing, keep it in step. A player that plays sound as one continuous run could let that track drift up to about N ms late by the end. Choose MKV if you use such a player." Shown only when 4.12 gives a sound track per-section edits; N is the sum of that track's overruns at the joins, rounded up. No other join shows it: in the sound-led layout every reading measured keeps the sound in step (E17 d).
- **K** (added after E17 h): "Frame N is not a keyframe. Exact starts for H.264 video with B-frames in MP4 or MOV are not yet confirmed to play smoothly in Apple's players, so this section starts M frame(s) early, at keyframe K." It is removed when the check in run plan section 6 is done.

**What the user is shown.**

- **Trim player, before joining.** The existing `cutSummary` line, "A section can only start on a keyframe…", is replaced by one of these:
  - Copy: "Exactly the frames you chose, without re-encoding." (unchanged)
  - Lead-in: "Frame N is not a keyframe. The join keeps the M frame(s) before it hidden, so players start exactly at frame N. Nothing is re-encoded. VLC may show a frame or two of the hidden part at the join."
  - Re-compression: "Frame N is not a keyframe. The join re-compresses frames N to P (M frames) without any loss of quality and copies the rest. That adds about X MB and a short encoding step."
  - Fallback: notice A, B, C or D, followed by the existing "Start at Frame K Instead" button.
- **Join check, before joining.** The `MEEDYA_JOIN_CHECK` result gains `starts`: a list with one entry for each clip that has a start, of the form `{clip, frame, method, frames, extraBytes, message}`. The Joining tab shows `message` under the clip's row. No approval is needed: these are not losses.
  - **Cost (#67).** The join check does not read whole packet tables. For each clip with a start, it reads only the video packets in a window around the start: `ffprobe -read_intervals <start-30s>%<start+30s> -select_streams v:0 -show_entries packet=pts_time,duration_time,flags`, widened once to ±120 s if no keyframe follows inside the window. A start given as a frame number is turned into a time from the frame rate, as the check does today, and the message says "about frame N". The job itself reads the full table, as it does today, and is the authority. `method` in the check is therefore a forecast, and the run log and completion message report the method actually used.
- **Run log and progress while joining.** Examples:
  - "Clip 2 (name): starting exactly at frame 87 by re-compressing frames 87–99 without loss (13 frames)…"
  - "…re-compressed pictures match the original pictures exactly."
  - "…Dolby Vision and HDR10+ data copied onto 13 pictures and checked."
  - "Clip 3 (name): starting exactly at frame 213 by hiding 13 lead-in frames (edit list)."
  - "Hiding lead-in frames and checking the edit lists…"
  - "Not copied onto re-compressed pictures: timing hints that described the old compression (buffering period, picture timing, decoded picture hash)." This line only appears when the source had them.
- **Completion message.** It lists any notice E lines. A successful exact start needs no extra line.

---

## 3. Settled from the owner's principles (no question needed)

0. **MKV exact starts are automatic for each cut, with no setting and no question per join** (owner, D-047).
1. **Replaced after D-050 and E15.** The earlier rule was "MP4 and MOV use hidden lead-ins, not re-compression". The owner (D-050): a hidden lead-in is not necessarily the choice for MP4 and MOV, because not every player supports it; the app should support several methods and choose by the circumstances of each cut.

   E15 shows a second exact method for MP4 and MOV: lossless re-compression with the run's setup data inside the video, in one `hvc1` sample description. It was exact in every decoder tested, including VLC 3, which had lost whole runs in the earlier layout.

   The choice for each cut is now made by section 4.11, with a setting and a per-section override. A lead-in remains the only exact method for H.264, and the fallback for HEVC cuts that cannot be re-compressed. It is still supported across the suite (D-042).
2. **H.264 in MKV starts at the keyframe and suggests MP4 or MOV** (E10: common players decode it wrongly, and D-038 rules that out).
3. **When something fails at run time, the app falls back to the keyframe start and says so** (owner instruction for this task).
4. **In an MKV join that has a re-compressed start, every keyframe carries its setup data (VPS, SPS, PPS) inside the video** when the source does not already. This is a packaging change: picture data is untouched, nothing is lost (D-044 holds), and it is reported in the log. Without it, MKVToolNix writes the lossless run's setup data into later keyframes and corrupts them (4.3.5).
5. **Pictures re-compressed losslessly carry every per-picture item of the source** (D-044, D-046), except the SEI messages that only describe the old compressed data: buffering period (0), picture timing (1), recovery point (6), active parameter sets (129), decoding unit info (130), decoded picture hash (132) and scalable nesting (133). These are listed in the log.
6. **MP4 and MOV joins hold a picture rather than cut sound (4.12, E17).** Settled from the principles, not asked: "never publish a wrong file" (the earlier layout was measured out of step in FFmpeg-based players, and damaged the first sound after trimmed joins there), "right first time" (one rule for every measured sound codec instead of a rule per codec), and "sensible" (MKV joins already hold the picture the same way; the hold is at most 0.1 s and was 0 to 76 ms in every case measured). The owner may overturn it; the alternative is 4.10.5's aligned edits with the decode-delay rule, which keeps pictures tight but lets players that play sound as one run drift 5 to 21 ms per join.
7. **H.264 with B-frames starts at the keyframe in MP4 and MOV until a person has watched such lead-in joins in QuickTime Player** (E17 h, notice K). Settled by "when unsure, change nothing": AVFoundation's reader stalled on some decodes, and what QuickTime Player does cannot be checked here. The lead-in stays available by choice, with the caution shown.

---

## 4. Implementation design

All Python is in `src/remux_helper.py` unless another file is named. Line numbers are left out on purpose, because the file is changing. Search for the function names.

### 4.1 Choosing the method

```python
EXACT_START_HEVC_PIX_FMTS = {'yuv420p', 'yuv420p10le'}
EXACT_START_SKIPPED_SEI = {0, 1, 6, 129, 130, 132, 133}   # describe the old compression only

def has_libx265():                       # cached; `ffmpeg -hide_banner -encoders` contains " libx265 "
def choose_start_method(movie, video, extension, packets, video_index, start, end):
    """Return dict(method, reason, wanted, first_key, next_key, frames)."""
```

- `wanted` is the index of the chosen picture in display order, from `frame_range_times`.
- `first_key` is the keyframe at or before it: the same rule as `plan_clip_trim`'s `earlier[-1]`.
- `next_key` is the first keyframe with a later display time than `wanted`, or None.
- The method is `'copy'` when `start` is None or 0, or when `wanted` is itself a keyframe (`packet['key']` and the same display time).
- Otherwise, first (both are additions to step 1):
  - A Dolby Vision clip gives `'keyframe'` with notice F while #74 is open, for every output. This covers any `dolby` value (the existing argument in `src/exact_starts.py choose_start_method`), and `dovi_configuration_record` side data on the stream.
  - An MKV output with the new keyword `reordered=False` set to True (track pairing reorders tracks) gives `'keyframe'` with notice G.
  - Existing calls keep working.
- Otherwise follow the table in section 2:
  - `extension in QUICKTIME_EXTENSIONS` and `video['codec_name'] in {'h264', 'hevc'}` gives `'lead-in'`.
  - `extension == '.mkv'` and `codec_name == 'hevc'` and `pix_fmt in EXACT_START_HEVC_PIX_FMTS`, and `field_order in (None, 'progressive', 'unknown')`, and the video has no enhancement layer (step 4.3.3 checks for NAL type 63), and `next_key` is not None, and `next_key` comes before the section's end, and `has_libx265()`, and `find_tool('mkvmerge')`, gives `'recompress'`.
  - Anything else gives `'keyframe'` with the matching notice.
- `frames` is the number of pictures to hide (lead-in) or to re-compress.

Add a plain-data unit-test table `EXACT_START_CASES` (codec, pix_fmt, extension, flags → method) that the Python tests use. The Swift copy (4.6) is checked by hand against it during review.

### 4.2 Planning the cut

Keep `plan_clip_trim` as it is: tests and callers rely on its return value. Add:

```python
def plan_exact_start(packets, video_index, start, end, subtitles, choice):
    """Return dict(kept, from_time, until, shown_from, lead_in, lead_in_frames,
                   recompress=[pts...], key_pts, chapter_zero)."""
```

- **`'lead-in'`.** Call `plan_clip_trim` exactly as today, so video and **sound** are kept from the keyframe. Then:
  - Set `shown_from` to the chosen frame's display time, `lead_in = shown_from - from_time`, and `lead_in_frames = choice['frames']`.
  - Keep subtitle tracks from `shown_from`, not from the keyframe. Use the same rule as today, with `from_time` replaced by `shown_from`, and run the "subtitle on screen across the cut" check at `shown_from`.
  - Chapters are clipped at `shown_from` (`chapter_zero = shown_from`), but are still written on the section's own timeline, which starts at the keyframe. The MP4 step maps them (4.5.3).
- **`'recompress'`.** Video is kept from `next_key`, in stored order from that packet on, dropping pictures shown before it: the same "orphaned" rule `plan_clip_trim` already applies at a keyframe start. Sound and subtitles are kept from `shown_from`, with today's rules applied to `shown_from`. Then:
  - `recompress` is the sorted list of display times in `[shown_from, key_pts)`.
  - `chapter_zero = shown_from`.
  - `from_time` becomes `shown_from`, so that "zero" for every track is the chosen frame.

Refuse with a `ValueError` (which leads to the fallback) if `recompress` is empty, or if any picture between the keyframe before the chosen frame and `next_key` is missing from the table.

### 4.3 MKV: lossless re-compression (`trim_join_clip`, method `'recompress'`)

All files go in the clip's existing staging folder `scratch / f'cut-{i}'`. The steps are in order, and each one is a function so that it can be tested.

#### 4.3.1 `encode_lossless_run(source, video, plan, folder)` writes `run.hevc`

Write `folder/'run.qp'` with the lines `0 I`, then `1 P`, … up to `n-1 P`, where `n = len(plan['recompress'])`. Then run:

```
ffmpeg -nostdin -v error -noautorotate -copyts -ss <first_key_time - 0.5 frame> -i SRC
  -map 0:<video index>
  -vf "select='gte(t\,<S - δ>)*lt(t\,<K - δ>)'"   # δ = a quarter of a frame; t is the source's own time because of -copyts
  -fps_mode passthrough -frames:v <n>
  -c:v libx265 -preset veryfast -pix_fmt <source pix_fmt>
  -x265-params "lossless=1:keyint=100000:min-keyint=100000:scenecut=0:open-gop=0:bframes=0:wpp=0:slices=1:info=0:repeat-headers=1:qpfile=<run.qp>:log-level=error"
  -f hevc run.hevc
```

- **Seek time.** FFmpeg adds the file's start time to `-ss`. Pass `first_key_pts - format.start_time - half a frame`, never the raw packet time. This matters for TS inputs and other files that do not start at 0. The `select` filter's `t` is the absolute packet time, because of `-copyts`.
- `-noautorotate` is mandatory (E9).
- Do not pass HDR options. FFmpeg passes the colour signalling over by itself (tested: identical `color_*`, sample aspect ratio and chroma location). Mastering-display and light-level SEIs come from the source in 4.3.3.
- Then check, with FFmpeg, that the profile equals the source's (`Main` or `Main 10`) and that `color_range`, `color_space`, `color_transfer`, `color_primaries`, `sample_aspect_ratio`, `chroma_location`, `pix_fmt`, width and height all equal the source's. Any difference means fallback.
- **Speed and stopping.** The encode is one FFmpeg process in the worker's process group, so Stop ends it (job_control) and the staging folder is removed. Report progress with `-progress pipe:1`, or by the size of `run.hevc`, as a fraction of `n`.

#### 4.3.2 `reference_hashes(source, video, plan)`

Run the same FFmpeg decode without the encoder: `… -vf select=… -pix_fmt <pix_fmt> -enc_time_base:v demux -f framemd5 -`. `-enc_time_base:v demux` keeps the source's own time base, so the times are exact for variable frame rate too. This gives the `n` reference hashes **and** their times (with `-copyts` the time column is the source's own time). Check that there are `n` of them and that the times equal `plan['recompress']`. Do the same for `run.hevc` (`ffmpeg -i run.hevc -pix_fmt <pix_fmt> -f framemd5 -`). The hash lists must be equal. This is the lossless proof.

#### 4.3.3 `copy_picture_metadata(source, video, plan, run_path)` rewrites `run.hevc` in place

1. Read the source packets from the keyframe before the chosen frame up to `next_key`:

   ```
   ffprobe -v error -select_streams <v> -read_intervals <first_key_time - ε>%<key_time + ε> -show_packets -show_data -show_entries packet=pts_time,flags,data -of json SRC
   ```

   Split each packet into NAL units. Use 4-byte length prefixes; read the size from `hvcC` byte 21 (`lengthSizeMinusOne`). Fall back to start codes if the payload starts with `00 00 01` or `00 00 00 01`, which is the case for TS inputs (D-045). Remove emulation prevention only to read SEI headers. Copied units stay byte for byte.
2. If any NAL in that range has type 63 (a Dolby Vision enhancement layer), stop and fall back (notice B).
3. **Per picture:** for each picture `p` in `recompress`, take the source packet with that display time and keep these units in order:
   - prefix SEI (type 39) and suffix SEI (type 40) units, rebuilt to hold only messages whose `payloadType` is not in `EXACT_START_SKIPPED_SEI` (if nothing is left, drop the unit). Log each skipped message's type by name. For scalable nesting (133), also log the payload types nested inside it, because it can wrap messages other than timing;
   - Dolby Vision RPU units (type 62).

   Record their SHA-256 values, in order, for 4.3.7.
4. **Per stream** (copied onto the first new picture only): from the keyframe packet before the chosen frame, take the SEI messages of payload types 137 (mastering display), 144 (content light level), 147 (alternative transfer), 148 (ambient viewing) and 149 (content colour volume), unless the source's own picture `S` already carries them.
5. **Rewrite `run.hevc`.**
   - Split it into access units. A new access unit starts at the AUD (35), or at the VPS (32) when there is no AUD; each x265 picture here begins with one or the other.
   - Remove every SEI unit that x265 wrote (types 39 and 40), so that no message is doubled.
   - In access unit `i`: put the copied prefix SEIs after the parameter sets and before the first slice; put the copied suffix SEIs after the last slice; put RPU units next.
   - Finally put the end-of-sequence unit `00 00 01 48 01` at the very end of the **last** access unit (tested order: slices, suffix SEI, RPU, EOS).
6. Verify by re-reading `run.hevc`: the per-picture list of non-x265 NAL hashes must equal the list recorded in step 3.

Tested equivalents: E8 used `dovi_tool inject-rpu` and `hdr10plus_tool inject`, which produced byte-identical RPU and HDR10+ units per picture. The design uses the direct copy instead, because it also carries captions (GA94 T.35), time codes and every other picture-level SEI, and it needs no extra tools. Keep `dovi_tool` and `hdr10plus_tool` as independent checkers in the tests.

#### 4.3.4 `stage_exact_section(...)` assembles the section with MKVToolNix

All timestamps are in milliseconds, which is MKV's default precision.

1. `head.mkv`, which carries the source's own track header (setup data, Dolby Vision configuration, colour, projection or orientation, language and flags):

   ```
   ffmpeg -nostdin -v error -i SRC -map 0:<v> -c copy -frames:v 0 -map_chapters -1 <stale_statistic_options for this one track> head.mkv
   ```

   Add `stale_statistic_options` (as `trim_join_clip` already does), so that the source's frame counts and bit-rate tags are not carried into the section.

   FFmpeg's own reader complains about this file; MKVToolNix reads it correctly (tested). Check with `mkvmerge -J head.mkv`: one video track and no frames.
2. `run.txt` is a timestamp file in format v2: the header `# timestamp format v2`, then one line per picture, `(pts - S) * 1000` with 6 decimals. Then:

   ```
   mkvmerge -q -o run.mkv --timestamps 0:run.txt run.hevc
   ```

3. `tail.mkv` is today's `trim_join_clip` FFmpeg command restricted to the video track. It uses the packet list `plan['kept'][video]` (from `next_key`, with the pictures shown before it dropped), with `setts` subtracting the key time. Check it with `verify_staged_packets`, then complete its setup data with `add_inband_setup` if 4.3.5 finds it incomplete. Never put `hevc_mp4toannexb` in the cutting command itself.
4. `video.mkv`:

   ```
   mkvmerge -q -o video.mkv head.mkv + run.mkv + tail.mkv
   ```

   Read the timestamp of the first `tail` packet: it is the `n`-th packet in stored order. It must equal `(key_pts - S)` to within 0.5 ms. MKVToolNix 103 places it **one frame late** after a lossless run (seen at 40 ms on every 25 fps test, both 8 and 10-bit). If it is off by `d` ms, run once more with `+ --sync 0:<-d> tail.mkv` and measure again. If it is still off, fall back.
5. `others.mkv` holds the non-video tracks, from `shown_from`. It is today's FFmpeg command with the video map removed and the `kept` lists from 4.2. Its time zero is `shown_from`.
6. `section.mkv`:

   ```
   mkvmerge -q -o section.mkv --track-order <source order> video.mkv others.mkv
   ```

   Then `restore_join_chapters(...)` with the chapters clipped at `chapter_zero`, as today.
7. **Orientation and properties (D-043).** Compare `join_track_signature` of every section track with the source track. That covers setup data (`extradata_hash`), orientation, language and flags. If only the orientation differs, copy the source's `projection_*` fields with `mkvpropedit section.mkv --edit track:v1 --set projection-pose-yaw=… --set projection-pose-pitch=… --set projection-pose-roll=…`. Set only the fields the source has; their names come from `mkvmerge -J` properties `projection_pose_*` (tested). Compare again; if anything still differs, fall back.

#### 4.3.5 Setup data inside the video, for MKV joins with a re-compressed start

MKVToolNix behaves like this (tested twice). When a later keyframe in an appended part has no in-band VPS, SPS or PPS, it **inserts the last ones it saw**. After a lossless run those are x265's, and the next keyframe decodes as garbage. It also does this for every keyframe of a later plain clip once in-band setup data has been seen.

This replaces the earlier rule, which checked only each clip's first keyframe and added the filter inside the cutting command, where `verify_staged_packets` would then fail. **Since the re-check (E14 d) it applies to every HEVC part that MKVToolNix appends**, with or without a re-compressed start: MKVToolNix also writes setup data into the keyframes of plain HEVC parts from MP4 and MOV, and the packet check then fails. It is built in step 2a (4.10.4); step 5 only adds use 1 below for the tail of a re-compressed section.

**Detection, for each staged part.** A staged part is a section file, the `tail.mkv` of 4.3.4, or an untrimmed source. Run `setup_coverage(path, video_index)`, which uses three stream-copy passes that read no picture data into Python (E13c):

```
ffmpeg -v error -i P -map 0:<v> -c copy -bsf:v "noise=drop=not(key)" -f framehash -hash sha256 -                            # K lines
ffmpeg -v error -i P -map 0:<v> -c copy -bsf:v "noise=drop=not(key),filter_units=pass_types=33" -f framehash -hash sha256 - # keyframes with an SPS
```

Then the same with `pass_types=34` (PPS) and `pass_types=32` (VPS). The part is complete when all four counts are equal.

**Two uses.**

1. **The tail of a re-compressed section** (4.3.4 step 3): stage it as there, **without** `hevc_mp4toannexb`, and check it with today's `verify_staged_packets`. If it is not complete, run `add_inband_setup` on it. This is always needed when the source's keyframe after the run lacks its own setup data, because the lossless run's setup data would otherwise still be in force there.
2. **Every other part of the join**, after cutting, track pairing (`arrange_join_clip`) and audio conversion, immediately before `append_join_clips`: run `add_inband_setup` on each part that is not complete. An untrimmed clip is then staged for the first time, as `scratch/'setup-{i}'/whole.mkv`.

**`add_inband_setup(before, folder, video_index)`** writes `after` with

```
ffmpeg -nostdin -v error -i before -map 0 -c copy -bsf:v:<n> hevc_mp4toannexb <stale_statistic_options> after.mkv
```

and then runs `verify_inband_setup(before, after, video_index)`. Every point must hold, or the clip falls back as in 4.4:

1. `scan_join_packets` on both files gives the same tracks and the same number of packets, in the same order, with equal times, durations and key flags. Every packet that is not a video keyframe has an equal `data_hash`.
2. The video keyframes, with setup data removed from both sides, are byte-identical. Compare the hash lists of `-bsf:v "noise=drop=not(key),filter_units=remove_types=32|33|34"` on both files (`-f framehash -hash sha256`). If the source's `hvcC` holds SEI arrays (`hevc_mp4toannexb` inserts those too), use `remove_types=32|33|34|39` instead, and log that keyframe SEI was compared only as a count.
3. `setup_coverage(after)` reports every keyframe with a VPS, an SPS and a PPS.
4. Inserted setup data comes only from the source. The distinct hashes from `-bsf:v "noise=drop=not(key),filter_units=pass_types=32|33|34"` on `after` must all be in the union of: that set on `before`, and the SHA-256 of the source's `hvcC` VPS, SPS and PPS units, each preceded by `00 00 00 01`, in `hvcC` order. Build that packet in Python from `extradata`; it is small. `filter_units` hands packets on with start codes, which is why this form is used: the hash matched in test.

These four points were run on a part whose keyframes had no setup data (the joined-MKV test in E4), with the following results:

- point 1 (packets that are not keyframes): equal;
- point 2: equal only with `39` removed, because the `hvcC` there holds an SEI array;
- point 3: 4 of 4 keyframes;
- point 4: one distinct hash, equal to the `hvcC`-built packet.

Picture data is proven unchanged by points 1 and 2. Point 4 proves that nothing foreign was added. The joined-output check (`verify_join_output`) then compares the join with these `after` files, so it needs no change.

Log: "Clip N: its keyframes now carry their setup data inside the video, as many files already do. Picture data is unchanged and checked."

Space: one extra copy of every part that is changed (counted in 4.7).

#### 4.3.6 Timing correction in the final MKVToolNix append

When sections that start with a lossless run are appended, MKVToolNix shifts their video against their sound (measured: 40 ms and 73 ms on the second and third sections). Change `append_join_clips(..., video_sync=None)` so that it accepts a list of milliseconds, one per source, and puts `--sync <video track id>:<ms>` in front of that source. Then, in `run_join_job`:

1. Append without corrections.
2. Call a new `measure_join_offsets(staged, output, movies, scratch)`. It is `verify_join_packets`' comparison, but instead of raising it returns, for each section, `video_delta - audio_delta` in ms. Use the median per track over the section.
3. If every value is 0 (±2 ms), go on to `verify_join_output` as today.
4. Otherwise run the append **once** more with `video_sync = [-value for each section]`. Apply the values measured in the uncorrected pass all at once: measuring again after a partial correction gives wrong values (tested). Then call `verify_join_output`.
5. If that fails, **do not** use today's FFmpeg path for a join that has any re-compressed start. FFmpeg's concat demuxer scrambles B-frame timestamps from MKV parts (E11). Raise `ExactJoinFailed(reason)` instead, which the whole-join fallback in 4.4 catches.

**Guard on the FFmpeg path (corrected after the re-check).** In `run_join_job`, the `reordered` case goes straight to `append_join_clips(..., None, ...)`, FFmpeg's concat. Joins with a re-compressed start must never reach it, so:

1. **Forecast `reordered` before the cuts**, the same way `run_join_job` works it out after them. `reordered` is true when `align_join_tracks` has to put a clip's tracks in another order. When the job has no `layout`:
   - take `baseline = [join_track_signature(t) for t in original_movies[0]['streams']]`;
   - call `align_join_tracks(source, copy.deepcopy(movie), baseline)` for every clip, on the original probes;
   - set `reordered` if any result's track indices are not in ascending order.

   If `align_join_tracks` raises `ValueError`, the forecast is "not reordered": the same call raises again after the cuts, and the job fails there as today. When the job has a `layout`, `arrange_join_clip` writes the paired order into the staged files, so the forecast is false. Pass the forecast to `choose_start_method(..., reordered=...)`, which gives notice G.
2. **Guard, as code, not an assertion** (Python drops assertions under `-O`). Add `class ExactJoinFailed(RuntimeError)` and `def refuse_ffmpeg_join(used_methods)`. When any method is `'recompress'`, it raises `ExactJoinFailed('A section that starts with re-compressed pictures cannot be joined by FFmpeg (docs/plans/exact-starts.md 4.3.6).')`.
   - Call it immediately before **both** calls of `append_join_clips(staged, output, None, movies)`. One call is the `reordered` (or no MKVToolNix) branch. The other is the retry after the MKVToolNix result fails verification.
   - Recompute `reordered` after alignment as today. If the forecast was false but the recomputed value is true, the guard still stops the FFmpeg path, and fallback level 2 (4.4) rebuilds the join with keyframe starts.
3. Tests: a join whose clips have the same tracks in a different order, with a start that would otherwise be re-compressed, gives notice G. A monkeypatched forecast that misses the reorder ends in attempt 2 with notice E, never in FFmpeg's concat.

#### 4.3.7 `verify_exact_section(...)`: what each check compares

| Check | Compares | Fails means |
|---|---|---|
| Pictures | FFmpeg `framemd5` of `section.mkv` decoded from 0 for `n` plus (pictures up to the following keyframe) pictures, against the source decoded over the same display times (`-copyts`, `select` on `t`) | wrong encode, or wrong setup data at the keyframe |
| Lossless run | 4.3.2 | encoder not lossless, or wrong pictures selected |
| Per-picture metadata | per displayed picture: SHA-256 values of copied SEI and RPU units in `section.mkv`, against the list from 4.3.3 | metadata lost or reordered |
| Copied packets | section video packets after the run: `data_hash` equal to the source's packets in the plan, except keyframe packets when 4.3.5 applied; for those, an FFmpeg `framehash` of the section and of the source, both through `-bsf:v filter_units=remove_types=32|33|34|35|39|40`, must be equal | a copied picture changed |
| Timing | run timestamps equal `run.txt`; first copied keyframe at `key_pts - S`; all copied packets keep one common offset (as `verify_staged_packets` checks) | MKVToolNix moved something |
| Other tracks | `verify_staged_packets` on the non-video tracks, as today | — |
| Track header | `join_track_signature`, field by field, including `extradata_hash` and `orientation` | header, orientation or flags lost |

The joined output is then checked by the existing `verify_join_output` against the staged sections, which is unchanged.

### 4.4 Fallback

There are three levels. Each one writes into **new folders**, because `trim_join_clip` calls `folder.mkdir()` and would fail on a folder that is already used.

`job_control.Cancelled` is a `BaseException` and is never caught by any of them, so Stop still works.

**Level 1: one clip, while cutting.** In the cutting loop of `run_join_job`:

```python
try:
    staged[i], movies[i] = trim_join_clip(sources[i], movies[i], start, end, scratch / f'cut-{i}', tables.get(...),
                                          method=choice['method'])
except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
    if choice['method'] != 'recompress':
        raise
    shutil.rmtree(scratch / f'cut-{i}', ignore_errors=True)          # free the space at once
    used_methods[i] = 'keyframe'
    notices_e.append(notice_e(i, error))
    staged[i], movies[i] = trim_join_clip(sources[i], original_movies[i], start, end, scratch / f'cut-{i}-keyframe',
                                          tables.get(...), method='keyframe')   # today's path
```

`original_movies = copy.deepcopy(movies)`, taken after `mark_auro_clips` and before the loop. It must be a **deep** copy. `trim_join_clip` replaces `movies[i]`, and other steps change the track dictionaries in place: `mark_auro_tracks` sets flags on them, and `align_join_tracks` reorders the lists. A fallback needs the untouched probe. A lead-in clip's MKV staging *is* today's keyframe cut, so it cannot fail here in a new way. Its failures happen in level 3.

**Level 2: the whole join, after the final append (MKV, and the MKV stage of MP4 or MOV).** Restructure `run_join_job` so that everything from "Cutting the chosen sections" up to and including the final `verify_join_output` is one function:

```python
def build_join(sources, movies, trims, methods, attempt_folder, job) -> (output, verified, staged, movies, templates)
```

It does the cutting, track pairing (`read_layout`, `arrange_join_clip`), audio conversion (`plan_lossless_audio`/`compare_join_clip`, `convert_join_audio`), alignment, staging and setup data (4.10.4, 4.3.5), append (4.3.6) and verification, all inside `attempt_folder`. `run_join_job` calls it with `scratch / 'attempt-1'` and the chosen methods. Level 2 applies when at least one method is `'recompress'` and one of these happens: `ExactJoinFailed`, or any `ValueError` or `RuntimeError` from the **staging and setup-data**, append or verification stages. It then does this:

- deletes `attempt-1` (space);
- sets every `'recompress'` method to `'keyframe'` and adds notice E to each of those clips;
- calls `build_join` again with `scratch / 'attempt-2'`, using the original probes (`original_movies`), the same trims, the same layout and the same audio choices.

Track pairing and audio conversion therefore run again from the start, on the new staged files. Nothing from attempt 1 is reused. **The staging and setup-data step (4.10.4) runs again in attempt 2** on its own new files, because since the re-check it applies to every HEVC part that MKVToolNix appends, not only to joins with a re-compressed start. If it fails in attempt 2, the join takes today's FFmpeg path (allowed, because attempt 2 has no re-compressed start), as it does when the MKVToolNix result fails verification. Lead-in clips keep `'lead-in'`, because their MKV staging is the keyframe cut in both attempts. If attempt 2 fails, the error is raised as today: the join fails and nothing is published.

The "Combining chapter sets", chapter-language, regional-language, export and recording-detail stages stay after `build_join`, unchanged, and work on whichever attempt succeeded.

**Level 3: MP4 or MOV after export. Replaced by 4.12 (E17); the text below is the superseded version, kept for the record.** Under 4.12 a lead-in section whose checks fail is planned again as a keyframe start (its lead-in pictures shown) with notice E, and any other failure stops the join with notice I; no plain export is published. Superseded text: since 4.10.5 every MP4 or MOV join whose sound tracks are all AAC, or that has no sound, gets edit lists; any other join comes here directly. If writing or checking them fails, or the planner finds a gap it cannot fill (4.5.4, 4.10.5):

- delete the new file and fall back to the already-verified export, which has keyframe starts and no edits;
- publish it only when the sound drift of that export, read from its own tables (4.10.5), is at most half a picture's duration in every sound track. Then add notice E for each lead-in clip, plus notice H;
- otherwise stop the join, publish nothing, and show notice I.

A failure **during** the export itself (`remux`) is not covered by level 3: the join stops as today.

The space check (4.7) must allow for attempt 2 coexisting with the already exported or staged files of the stages after it. It does, because attempt 1 is deleted first and attempt 2 is never larger than attempt 1.

### 4.5 MP4 and MOV: hidden lead-ins

The joined MKV is staged exactly as today, because lead-in sections are cut at the keyframe. The new step runs on the exported MP4 or MOV, **after** `remux(...)` and `keep_recording_details(...)`, and before the "input changed" check and `publish_file`. It is skipped when no clip has `lead_in_frames > 0`.

New module `src/mp4_edits.py`. It uses `library_metadata.box`, `atoms` and `mp4_movie_index`, or the same small helpers as in `exact/stsd2.py` and `exact/editlist.py`. Pure Python, moov-only.

#### 4.5.1 Inputs

- From `verify_join_output` on the MKV: the section boundaries (`bounds`).
- From the staged movies: each section's number of video packets, and `lead_in_frames`.

Read the exported file's own sample tables (`stts`, `ctts`, `elst`, `mdhd`, `mvhd`) to get exact integer times. Do not use the MKV's rounded milliseconds.

#### 4.5.2 `plan_lead_in_edits(moov, sections)`

For section `i`:

1. Its video samples are a run of consecutive sample numbers (the cumulative packet counts).
2. Its display times are `dts + ctts`, from `stts` and `ctts`.
3. Sort them. `media_start` is the `lead_in_frames`-th smallest of them (0-based), and `media_end` is the end of the latest-shown sample of the section.
4. The video edit is `(media_time = media_start, duration = media_end - media_start)`.
5. **Replaced by 4.10.5 (re-check).** The built writer computes each sound edit from the video clock, as `media_time = round(t_visible_start × audio_timescale + audio_offset)`. That is wrong as soon as a section's sound has priming or end padding: in MP4 the sound is one run of packets, so each later section's sound sits further along the media timeline than the video clock says. The writer must place each section's sound edit from that section's own sound packets, after setting the true sample durations (4.10.5).
6. Every section gets an edit, including those without a lead-in, so that the gaps left by the existing join are closed. This was tested (E6, E14 g). The video edit's length is the section's own length: the time from its first shown picture to the end of its last picture, where the last picture lasts the section's usual picture duration. It is not the stretched duration that the export gives the last picture before a join point.
7. **Movie timescale.** Set `mvhd.timescale` to the video media timescale, so that video edit durations are exact. Rescale `mvhd.duration`, every `tkhd.duration` and every other track's existing `elst` durations to match. Partly tested since then (E14 g): AVFoundation's reader accepted timescale 16000 with 30 fps and 23.976 fps video and placed every section exactly. QuickTime Player's window was not tested. If Apple ever fails to accept it, keep 1/1000 and round each edit's duration down to the millisecond, giving the remainder to the next edit. That keeps the total exact, and the error stays under 1 ms per seam.

8. **Decode times (added after E17).** Rebuild the video's decode times by the decode-delay rule of 4.12 before writing the edits. Without it FFmpeg-based players show every later section late by the difference in decode delay (E17 a), 66.7 ms for lead-ins after a whole section (E17 c). Edit durations and the media gap at each join also come from 4.12 (the held last picture).

Refuse (then fall back) if a track has an edit list other than one entry, or one empty entry plus one entry; if there are several video tracks; or if any audio or video `media_time` comes out negative.

#### 4.5.3 `retime_text_tracks(moov, visible_map)`

`visible_map(t)` takes an old presentation time to a new one. Times inside a hidden range map to the end of that range.

- **Subtitle tracks** (`tx3g`, `text` handlers other than the chapter track): rebuild `stts` from each sample's mapped start time. A sample that falls wholly inside a hidden range keeps its data but gets duration 0 and is **removed** from the table: rewrite `stsz`, `stsc` (one sample per chunk) and `stco` or `co64` from the kept samples. No sample can cross a cut, because of the subtitle check in 4.2.
- **Chapter track** (the track named in the `tref`/`chap` of the video track): handle it the same way. A chapter that starts inside a hidden range moves to the visible start. If two chapters end up at the same time, keep the later one. Also rewrite `udta/chpl` (Nero, in units of 100 ns) if it is there.
- Do **not** give text tracks edit lists (E7).

#### 4.5.4 Writing the file and `verify_hidden_lead_ins(before, after, plan)`

The export usually uses `+faststart`, so the moov comes before the media data. It may also come at the end (`rewrite_index`). Write a new file in the same staging folder:

- Copy the top-level boxes **in their original order**, so that `ftyp` stays first, and put the new moov where the old one was.
- Shift chunk offsets with `recording_details._shift_offsets(body, after=<end of old moov>, delta=len(new_moov) - len(old_moov))`, the same helper `recording_details.restore` uses. Offsets before the moov (moov at the end) do not move.
- **Past 4 GB:** before computing `delta`, turn every `stco` whose largest shifted entry would exceed `0xFFFFFFFF` into `co64`. Then compute `delta` from the final moov size and shift. Extend `_shift_offsets` with a `widen=True` option for this, or add a sibling `widen_chunk_offsets(moov)`, and add a unit test with a synthetic moov whose offsets cross 4 GB.
- Change nothing else.

Then check:

1. `ffprobe -ignore_editlist 1 -show_packets -show_data_hash sha256` on `before` and on `after`: the lists (stream, size, hash, dts, pts) must be identical.
2. The edits read back equal the plan, as integers.
3. **FFmpeg presents exactly the planned pictures** (redefined after the independent check). FFmpeg reads ahead into the next section at the end of each edit and lists those packets again, marked discarded: 401 listings for 300 stored packets in E13a. So the rule must ignore discarded listings, and compare what is **not** discarded:
   - Read video packets of `after` with edit lists (`ffprobe -show_packets -show_data_hash sha256 -show_entries packet=flags,data_hash`) and keep those without `D`.
   - Read the planned visible packets from `before` with `-ignore_editlist 1`: the packets whose media display time (`pts`) falls inside an edit, `media_time ≤ pts < media_time + duration`, using the planned edits converted to seconds.
   - The two must be equal **as multisets** of hashes. Use counts, because tiny packets can repeat byte for byte. The total must equal the planned number of visible pictures.

   Tested on `syn/leadin.mp4`: 250 against 250, equal. Sound: the same rule, allowing one packet more or fewer at each seam, because FFmpeg rounds sound edits to whole packets.
4. Every moov box except `mvhd`, `tkhd` durations, `edts`, and the re-timed `stts`/`stsz`/`stsc`/`stco` of text tracks must be byte-identical (compare a canonical dump). In particular, `tkhd` matrices must be unchanged (D-043).
5. `ffprobe -show_chapters` gives the planned visible chapter times (±1 ms). The subtitle packet times, read with `-show_packets`, equal the plan.
6. Decode `after` with FFmpeg around each seam, from 3 pictures before to 3 after. The picture sequence must equal the source pictures for those positions. Compare by sequence, not by time (E6: FFmpeg's B-frame timing is off by one picture).

If any check fails, delete `after`, keep `before`, and take notice E for every lead-in clip.

### 4.6 Swift (`src/TrimPlayer.swift`, `src/MacRemuxHelperApp.swift`)

1. `ClipTimeline.read`: add `stream=codec_name,pix_fmt,field_order` to the ffprobe call (one extra `-show_entries` query, run once). Store `codec`, `pixelFormat` and `interlaced`.
2. Add `enum StartMethod { case copy, leadIn(Int), recompress(Int), keyframe(String) }` and `func startMethod(start: Double?, end: Double?, destinationExtension: String) -> StartMethod`. It mirrors section 2. Dolby Vision profile 7 and missing tools cannot be seen here: the join check reports them.
3. `TrimPlayerView` gains `let destinationExtension: String`. The call site passes `workflow`'s chosen output extension. `cutSummary` shows the texts from section 2, with the existing button only for `.keyframe`.
4. `JoinCheck` gains `struct Start: Decodable { let clip: Int; let frame: Int; let method: String; let frames: Int; let extraBytes: Int64; let message: String }` and `let starts: [Start]?`. Show `message` as a caption under the clip row. The worker is authoritative.

### 4.7 Space estimate (`section_bytes` and `run_join_job`)

Add `exact_start_bytes(movie, choice)`:

- `'lead-in'`: 0 per clip. Add **one output size** to the job (the edit-list step writes a new file), that is, `factor + 1` for MP4 and MOV whenever any clip has a lead-in.
- `'recompress'`: `n × width × height × 1.5 × (2 if pix_fmt is 10-bit else 1) × 0.5 × 3`. The 0.5 is above the measured 0.18–0.23 of raw size; the 3 counts `run.hevc`, `run.mkv` and `video.mkv`/`section.mkv`. When a join has a re-compressed start, also add the size of every part that 4.3.5 may complete with setup data: every untrimmed clip, plus one more copy of each trimmed part. This is counted in advance, because detection only happens after the cuts.

- **Step 2a (4.10.4):** add the size of every untrimmed MP4, MOV or M4V clip that has AAC sound or HEVC video, which is staged once more before MKVToolNix appends it, plus one more copy of each trimmed HEVC part that needs setup data. The MP4 or MOV edit step writes one more output file, so add one output size whenever the output is MP4 or MOV.

Report it in the join check `starts[].extraBytes`, and use the existing "Not enough free space…" message unchanged.

### 4.8 Stop handling

No new mechanism is needed. FFmpeg, ffprobe and mkvmerge run in the worker's process group. Stop sends them SIGTERM and then SIGKILL, raises `Cancelled`, and `job_control.staging` removes `cut-i/` with `run.hevc` and the rest. The new MP4 written in 4.5.4 is in the staging folder until `publish_file`. Do **not** wrap encoding in `unstoppable()`.

Add one test: Stop during `encode_lossless_run` (a monkeypatched slow command) leaves no files and exits 130.

### 4.9 Documentation (part of each step; D-039 and the workstation rules)

- `docs/USER_GUIDE.md`: a "Starting a section on any frame" topic. It covers the three methods in plain words, what each output does, why MKV H.264 starts at a keyframe, the VLC note, and space and time.
- `docs/PROJECT_PLAN.md`: replace the "exact starts" findings with section 1 here, and correct the VLC record (E12).
- `docs/decisions/`: a new record, "Exact-start method for each output", applied from D-038 and D-040. It holds the table in section 2, and it rules out MP4 re-compression, single-description renumbering and H.264 lossless in MKV. Add it to the README index. The owner's answer on MKV defaults is already recorded as D-047.
- Issue #65: a comment with the evidence summary and a link to this design's commit.

### 4.10 Step 2a (#45): sound priming, HEVC setup data and sound position at join points

**Why it was redesigned.** The first fix was to stage MP4 and MOV clips with AAC through FFmpeg into MKV. It worked only for whole H.264 clips. The re-check and the measurements in E14 found four more problems:

- trimmed sections lose their priming packet;
- MKVToolNix rewrites HEVC keyframes;
- the priming check never ran;
- in MP4 and MOV the sound drifts later at every join point.

All the measurements and fixes below come from the app's own join code on generated clips (E14). The commands are in 9.8.

**What changes, in order of the data flow.**

#### 4.10.1 Read priming and end padding correctly (`scan_join_packets`)

FFprobe 9.0.2 reports them under the keys `side_datum/skip_samples:skip_samples` and `side_datum/skip_samples:discard_padding`. Map each key that ends in `:skip_samples` or `:discard_padding` to `skip_samples` or `discard_padding`. Keep accepting the bare names that older FFprobe versions print. Add a unit test that parses one line in each form.

#### 4.10.2 The rule at each join point (`verify_join_packets`)

With 4.10.1 in place, every join of two AAC clips fails today, for a reason that is not a fault. MKV can hold a start skip only once per track, as `CodecDelay`. So MKVToolNix and FFmpeg keep every later section's first sound packet (its priming) but drop its skip mark. They keep end padding (`DiscardPadding`) everywhere. The rule:

- **Section 1:** every packet's priming and end padding must be equal, as today.
- **Sections 2 onwards:** the section's **first** packet in each sound track may arrive with skip 0 where the staged part had a skip S > 0. Its time and content are still compared as today. End padding must be equal on every packet, and every other value must be equal.
- Return, for each later section and sound track, the skip that was dropped ("priming played"). 4.10.5 uses it, and the log gets one line: "MKV keeps sound priming only at the very start. At each later join point about N ms of decoder start-up sound is played while the previous picture stays on screen. Sound and pictures stay in step."
- **Added after P04 (#108, E16 g).** A section's **last** packet in each sound track may arrive with a longer duration than the staged part gave it, when the staged duration was shorter than one sound frame (`frame`, 4.10.5) and the joined duration is one full frame (both within the 2 ms tolerance). FFmpeg writes end padding in MKV this way (a shortened last block), and MKVToolNix lengthens the block when it appends. Its time and content are still compared. Return these as "end padding played" with the number of samples (`frame` minus the staged duration in samples), and add them to the same log line ("…about N ms of decoder start-up and end sound is played…"). Only the last packet of a section, and only a lengthening to one full frame, is allowed; anything else still fails.

This matches what was measured (E14 b): each later section's pictures start 21 ms (23 ms) after the previous ones end, and the priming plays during that time. In MP4 and MOV, 4.10.5 removes both.

#### 4.10.3 One extra sound packet before an AAC cut (`plan_clip_trim`, and so `plan_exact_start`)

The rule applies to each sound track that meets all three conditions:

- its codec is AAC (any profile);
- the source declares a start skip (the first packet has `skip_samples > 0`, or the stream has `initial_padding > 0`);
- the section does not start at the track's first packet.

For such a track, also keep packets before the first kept one. **How many** (revised after P04, #107, E16 h and f). Write S for the declared start skip and `frame` for the track's sound frame length (4.10.5, `sound_frame_length`):

| Output | Section | Packets kept before the first packet that starts at or after the section's first picture |
|---|---|---|
| MKV | the first section of the join | `ceil(S / frame)`: 1 for S = 1024, 3 for Apple's 2112. MKV applies the codec delay S to this section only, so this many are needed for no real sound to be skipped. |
| MKV | later sections | 1, as before. MKV drops their skip mark (4.10.2), so nothing is lost; more packets would only lengthen the start-up sound played at the join. |
| MP4, MOV | every section | `max(2, ceil(S / frame))`: one packet that only starts the decoder, plus the packet that holds the cut. 4.10.5 then has real, correctly decoded sound at the first picture and up to one packet before it. **Since 4.12 (E17 i) this applies to every sound codec that 4.12 accepts, with at least 3 for MP3** (its bit reservoir), and 2 for PCM (harmless). |

**For MP4 and MOV only, the end changes too, for every AAC track (since 4.12: every sound track)** (whether or not the section starts at its first packet): keep every sound packet that **starts before** the section's last picture ends (`packet['pts'] < ends`), not only those whose middle is before it. The section's sound then reaches its last picture's end, so 4.10.5 needs no gap there. Other codecs keep today's end rule (they get no edits, and level 3 was measured with today's rule). Pass the output container and the section's place to `plan_clip_trim` and `plan_exact_start` (new arguments `quicktime=False` and `first_section=False`); `trim_join_clip` gets them from `run_join_job`, and the lead-in and re-compression paths pass them through. MKV keeps today's end rule.

- The staged MKV inherits the source's codec delay, so the first packet is decoded and skipped, never played. It gives the decoder the one frame of history that AAC needs. Without it, the codec delay is applied to real sound: 21 ms of the section's sound is lost (E14 c).
- `verify_staged_packets` covers the extra packets, because they are in `kept`.
- Also check that the staged part's first sound packet carries the declared skip.
- The extra packets put the part's first sound up to `max(2, ceil(S / frame))` frames before its first picture (about 43 to 64 ms). MKV holds that, and MKVToolNix and the checks of 4.10.2 accept it (E16, all joins verified). Any later FFmpeg copy of such a part must keep its times: see `add_inband_setup` in 4.10.4.
- `report_lost_cut_sound` (#107's log line) no longer applies to AAC: with these counts nothing is lost. Keep it for other codecs with a start skip.
- Only AAC was tested. Other codecs with a start skip, such as Opus with its 80 ms pre-roll, keep today's rule, and the log says "Sound may start up to N ms late at this cut (codec)." Opus pre-roll is an issue to file, not part of this step.

#### 4.10.4 Staging before MKVToolNix appends (`run_join_job`, `stage_for_append`)

This runs after cutting, track pairing and audio conversion, and immediately before `append_join_clips` with MKVToolNix. It applies to each part that is still an original MP4, MOV or M4V file (an untrimmed clip) when either of these holds:

- one of its sound tracks has a declared start skip (4.10.3); or
- its video is HEVC and `setup_coverage` (4.3.5) finds keyframes without in-band VPS, SPS or PPS.

**Every codec, not only AAC** (correction 27, #129): a builder measured that limiting this staging to AAC breaks whole AC-3 joins and does not cure MP3. Keep it for any sound track that declares a start skip.

Stage each such part once, as `attempt/stage-{i}/whole.mkv`:

```
ffmpeg -nostdin -v error -n -i SRC <-map 0:i for each track> -c copy [-bsf:v:<n> hevc_mp4toannexb]
       -map_chapters -1 <stale_statistic_options> whole.mkv
```

- **Without the filter**, check it with `verify_staged_packets` for every packet of every track.
- **With the filter**, check it with `verify_inband_setup(SRC, whole.mkv, video_index)` (4.3.5, points 1 to 4). Those points compare the source and the staged copy directly; the packet payloads are framed the same way in MP4 and MKV.

For trimmed HEVC parts (`cut-{i}`) whose `setup_coverage` is incomplete, run `add_inband_setup` (4.3.5) after the cut is verified, never inside the cutting command. **`add_inband_setup` must keep the part's times:** add `-copyts` before `-i` and `-avoid_negative_ts disabled` before the output (E16 j). Without them FFmpeg moves the whole part so that its earliest sound packet starts at 0, which the check refuses as soon as a part carries more than one packet of sound before its first picture (4.10.3).

- H.264 parts need no setup data (E14 d: H.264 joins verify without it).
- The FFmpeg joining path is unchanged.
- MP4 and MOV clips with chapters are still refused in Joining (#43). When #43 lands, its package must check these staged copies with chapters.
- Space: one extra copy of each staged part (4.7).
- `ValueError` or `RuntimeError` from this stage: the join behaves as when the MKVToolNix result fails verification. It takes today's FFmpeg path when no section is re-compressed, and level 2 of 4.4 applies otherwise.

#### 4.10.5 MP4 and MOV: setup data at export, and one edit per section (`mp4_edits`)

**Superseded in part by 4.12 (E17, corrections 19 to 28).** 4.12 replaces "Which joins get edits", the sound edits, the level 3 drift rule and the notices below. It keeps: setup data at export (the next two paragraphs), true sound sample durations, the section facts, the moov writer, checks 1 and 2, text and chapter re-timing, and this section's aligned sound planner, which 4.12 still uses for a sound track that runs longer than the pictures' layout allows. **Earlier text:** Redesigned after P04 (E16, corrections 12 to 18). What `99d2a22` built stays where it is not named here: true sound durations, video edits, the moov writer, checks 1 and 2, notices and their plumbing. What changes: which joins get edits, how sound edits are placed (no empty edit inside a track, later edits start on whole packets), the placement check, the level 3 drift, and SEI at export.

**Setup data at export.**

- When every HEVC source in the join lacked in-band setup data (all of it was added by 4.10.4 or 4.3.5), and **no section is re-compressed** (a re-compressed run needs its own setup data in-band, 4.11), the export to MP4 or MOV removes it again: add `-bsf:v:<n> filter_units=remove_types=32|33|34` for the HEVC track in `remux(..., apple_hevc=True)`. The output then holds the sources' own packets, and `hvc1` is used as the standard intends (all setup data in the sample description).
- **SEI (#112, E16 i).** `hevc_mp4toannexb` also copies the SEI units of the sample description (`hvcC`) into every keyframe. Remove them too, by using `remove_types=32|33|34|39`, **when no packet of any HEVC source carries an SEI unit (type 39) of its own**. Test each source with a new `sei_packet_count(path, video_index)` = `len(packet_framehashes(path, video_index, 'filter_units=pass_types=39'))` (a packet left empty by the filter is not listed), and keep the answer in the part's facts next to `setup_added`. The sample description keeps its SEI (FFmpeg copies `hvcC` as it is), so nothing is lost. When any source packet carries SEI of its own, remove only 32, 33 and 34 and log: "The keyframes keep a copy of the messages (SEI) from the video's setup data, because this video also carries messages of its own and the two cannot be told apart. Pictures are unchanged." Removing type 39 there would also remove the source's own messages, such as HDR10+.
- Checks, through the filter actually used: `setup_coverage(export)` finds no keyframe with setup data; the export's HEVC `framehash` equals the joined MKV's `framehash` taken through the same filter; and when 39 was removed, `sei_packet_count(export)` is 0.
- When any source carried its own in-band setup data, keep it all: AVFoundation decodes `hvc1` both ways (E14 e).

**Which joins get edits.** A join into MP4 or MOV gets edits when **every sound track is AAC** (`codec_name == 'aac'`, any profile), or when it has no sound. Any other sound (AC-3, E-AC-3, MP2, MP3, DTS, PCM, ALAC, FLAC, Opus) goes straight to level 3, without trying edits: only AAC was measured with this design, and AC-3 with edits measured worse in Apple than without (E16 f). Level 3 publishes the plain export when its measured drift is small, which it is for whole AC-3 clips (E16 e). The unedited behaviour of those codecs is an issue to file (run plan, P04b).

**Section facts.** `verify_join_packets` returns, for each section and from the staged parts it already reads (as built):

- the number of video packets, and the number of lead-in pictures (0 until step 3);
- `length`: the time from its first shown picture to its last shown picture, plus the section's most common picture duration, from the source's own times (as built);
- for each sound track: `packets`, `skip`, `padding`, `lead` (the first kept sound packet's time minus the first **shown** picture's time, from the source's own times, as built), and **new: `cut`**, true when the section's first sound packet is not the first packet of that track in its source (the trim plan kept packets before a cut: `kept[index][0] > 0`). Untrimmed parts have `cut` false.

**True sound sample durations.** As built: each AAC track's `stts` becomes one entry `(packets, frame)` and its `mdhd` duration matches. `frame` comes from `sound_frame_length` (the largest `nb_samples` of the first 16 decoded frames, because FFprobe 9.0.2 prints no `frame_size`; the export's usual `stts` duration must agree within 1 ms, #113 point 1; this reading is accepted). The other rows of the old codec table are no longer used, because only AAC gets edits.

**Edits.** Times are in ticks; the movie timescale is the video's (4.5.2 point 7).

- **Video**, section k: as built. One edit, `duration = length_k`, `media_time` = the media time of the first shown picture (after the lead-in, 4.5.2). Write `T_k` for the presentation time at which section k starts (the sum of the earlier video edit durations).
- **Sound**, for each AAC track, worked out with exact fractions. For section k:
  - `M_k`: the media position of the section's first packet, the sum of `packets × frame` over the sections before it. `F_k = packets_k × frame`: the section holds coded sound for media positions `M_k` to `M_k + F_k`, end padding included.
  - `p_k = M_k − lead_k × rate`: the media position of the sound that belongs with the section's first shown picture.
  - `R_k`: the first media position whose sound is usable: `M_k + frame` when `cut` (the first packet only starts the decoder), otherwise `M_k` (an untrimmed clip's first packet is its own encoder start-up, near silence).
  - **Section 0** starts its sound edit at presentation time 0 with `media_time = round(p_0)`. FFmpeg places a track's first edit to the sample (E16 d), so it needs no packet boundary. If `round(p_0) < R_0` the section's sound starts after its first picture: write one empty edit of `(R_0 − p_0) / rate` first, then the edit from `R_0`. That leading empty edit is the only empty edit a sound track may have (FFmpeg's own muxer writes this form for a late sound start; not measured in E16, so checks 3a and 3b are what cover it).
  - **Each later section k** switches from section k−1's sound at a **packet boundary of section k**, `b = M_k + j × frame` for a whole number j, so that FFmpeg starts the edit exactly where it should (E16 d). Choose b as follows:
    1. Candidates are the boundaries with `R_k ≤ b ≤ p_k + rate / 1000` and, when `cut`, `b ≥ p_k − frame` (at most one packet of the clip's sound from before its cut is used). The 1 ms of tolerance is needed because source times can be rounded: an MKV source gives a 1024-sample skip as 21 ms, which without it would put the switch a whole frame too early, into the clip's start-up sound (seen in E16 g before the tolerance was added). Try the candidates from the latest down.
    2. For a candidate, the switch time is `s = T_k − (p_k − b) / rate`, rounded to the nearest movie tick. Accept the first candidate for which section k−1's edit still has coded sound up to s: `m_{k−1} + (s − s_{k−1}) × rate ≤ M_{k−1} + F_{k−1}`, where `m_{k−1}` and `s_{k−1}` are section k−1's own edit start.
    3. If there is no candidate because the sound starts after the picture (`p_k < R_k`), try `b = R_k` with `s = T_k + (R_k − p_k) / rate`, under the same test, and only when `R_k − p_k ≤ frame`. Section k−1's own sound (its end padding, for an untrimmed clip) then carries on briefly past its last picture. Not measured in E16 (no fixture needed it); checks 3a and 3b cover it.
    4. If nothing is accepted, the sound cannot be lined up without a gap. Raise `ValueError` with the reason in plain words, for example "the sound of clip 2 (name) stops 181 ms before its pictures do" or "…starts 40 ms after its pictures do", taken from how far the coded sound falls short. Level 3 then decides.
  - Section k's sound edit runs from its switch time to the next section's switch time, with `media_time = b` (or `round(p_0)` for section 0). The last section's edit ends at the end of the video; if its coded sound runs out first (`M_k + F_k`), it ends there instead, without an empty edit after it.
  - Log the largest rounding (at most half a movie tick) and, once, the largest distance between a switch and its picture start: "At each join the next section's sound starts up to N ms before its first picture, so that every player starts it on a whole sound frame. Sound and pictures stay in step."
- **Text and chapter tracks** are re-timed by 4.5.3 and checked by 4.5.4 check 5 (built in P05). Any other kind of track still takes level 3 (4.4).

What this does (E16 f): Apple places every section's sound to within 0.05 ms, FFmpeg by time to within 0.02 ms, whole and trimmed, H.264 and HEVC, AAC from FFmpeg or Apple, MP4, MOV and MKV sources. For untrimmed clips with the usual 1024-sample skip the switch falls exactly on the picture start. Between trimmed sections it falls up to one sound frame before it (18.7 ms and 2.5 ms in E16), and in that moment Apple plays the next clip's own sound from just before its cut, sample for sample. A section's end padding fills the short gap when its sound is a little shorter than its pictures (HEVC 23.976 fps: 4 ms of 17).

**Checks** (`verify_join_edits`). Checks 1 and 2 are as built (only the AAC tracks' `stts` and `mdhd` durations, `edts`, `mvhd` and `tkhd` durations change; every sample's size and data are unchanged). Check 3 is replaced by 3a and 3b:

- **3a. Placement, from the written file's own tables**, separately from the plan. For each AAC track: read its edits and the per-section packet counts; work out `M_k`, `F_k`, `p_k` and `R_k` again from the written `stts` and the section facts; take `T_k` from the written video edits. Then:
  - the sound edits are, in order: at most one empty edit, first; then one edit per section, whose media range lies inside that section's coded range `[M_k, M_k + F_k)`;
  - each section's edit starts at or after `R_k`, and for every section after the first its `media_time − M_k` is a whole number of frames;
  - the presentation time at which `p_k` plays, `c + (p_k − media_time) / rate` for that edit's start c, equals `T_k` within 1 ms. This is the sync check. A switch after the picture (step 3) gives a `p_k` just before the edit, and the formula still holds;
  - the switch is within `max(frame, skip_k)` samples plus 1 ms of `T_k` (one frame of sound from before a cut, or an untrimmed clip's own start-up sound);
  - the sound edits last as long as the video edits, or less only where the last section's sound runs out.
- **3b. What FFmpeg plays**, as built and kept: read the AAC packets with edit lists; every packet wholly inside an edit must be presented (not marked discarded), no packet wholly outside every edit may be, and a packet that an edit's start or end cuts through may go either way. The video half is as built (the presented pictures equal the planned visible ones, as a multiset). **Verdict on the builder's reading (#113 point 3):** it is right, and stricter than the old "one packet at each join point", which forgot the end of the file and the first edit's start. It refused `99d2a22`'s files because FFmpeg really did play wrong sound in the empty edits (E16 c). With the aligned edits it passes with nothing outside (E16 f).

**Fallback: level 3** (4.4). Used when a join has sound other than AAC, a track that cannot be re-timed, when the planner raises (step 4 above), or when writing or a check fails. It decides on the **plain export's measured drift**, read from that file's own tables (`plain_export_drift(path, facts)`, in `mp4_edits`):

- for each sound track and section k: d_k = (the presentation time at which media position `p_k` plays in the plain export, counting the sound as one run of `packets × frame` samples, through the export's own sound edit list) minus (the presentation time of section k's first picture in the plain export, from its video sample table and edit list). `mp4_edits._offset` gives each track's edit offset;
- the drift is the largest |d_k|. It matched every unedited measurement within 0.35 ms (E16 e), where the old estimate was about three times too large and refused joins that were within 8 ms (#113 point 2).

Publish the plain export with notice H when the drift is at most half the shortest picture duration, and stop with notice I otherwise; both name the reason. When the drift is 2 ms or less, log it instead of showing notice H ("Sound at each join point is within N ms."). Section sizes: for AAC, `packets × frame` as above; for other sound, the sum of the section's sample durations in the plain export's own `stts` (MKV rounds each time to the millisecond, but the sums telescope, so a section's total is right to about 1 ms). Validated on AAC and AC-3 (E16 e).

**Wrong as written for sound other than AAC (found while building P04b, #121).** The stored durations stretch over the gap at each join point, so their sum reports trimmed AC-3 sections as in step (0 ms) where AVFoundation and one-run decoding put them 24 and 48 ms early. E16 e had counted AC-3 as packets × 1536. As first built, drift was measured only for AAC, and a join of two or more sections with other sound was refused.

**AC-3 since measured (D-055, #121).** A section's size is `packets × 1536`, after decoding the track and finding exactly 1536 samples in every packet. The sound is saved only when `max(|d_k|, |d_k − 256 / rate|) + 1 ms` is at most half a picture, because AVFoundation plays AC-3 256 samples earlier than the tables say (measured at 32, 44.1 and 48 kHz). Other sound is still refused.

**What the user is told.**

- MKV: nothing new besides the log lines of 4.10.2. Sound stays in step in players that follow timestamps.
- MP4 and MOV: notice J in the join check, reworded: "Apple players, and players that follow the file's timing, keep the sound in step at every join point. A player that plays the sound as one continuous run could let it drift up to about N ms late by the end of this join. Choose MKV if you use such a player." N is the number of join points times one sound frame, rounded up, as before; it is shown for AAC joins of two or more sections.
- The guide's Joining topic gets a "Sound at join points" paragraph: in MP4 and MOV the app lines the sound up with edit lists without re-encoding; at a join between trimmed sections the next section's sound may start up to about 1/40 of a second before its first picture; a clip whose sound stops or starts well away from its pictures cannot be joined into MP4 or MOV without the sound going out of step, and the app then suggests MKV.
- Notices H and I as before, with the measured N and the reason from the planner or the check.
- Can it be fixed for every player without re-encoding? **Not completely.** AAC can only be cut at whole packets without re-encoding. With the aligned edits, Apple and players that follow timestamps are in step (E16 f); a player that plays the sound as one run drifts up to about one sound frame per join, as it does today without edits (E16 b, f). MKV keeps the sound in step through its timestamps (E14 b).

**Tests** (in `tests/test_joining.py` and `tests/test_mp4_edits.py`). Fixtures as in E14 (`tests/media_fixtures.py`), plus variants made the same way: Apple-encoded AAC (`-c:a aac_at`, skipped when that encoder is missing), FFmpeg-written MKV clips, one clip whose sound is 0.2 s shorter than its pictures, and AC-3 (`-c:a ac3`). Measure as in E16: Apple with `tests/apple_check.py`, FFmpeg by time with `media_fixtures.timed_sound`.

1. `scan_join_packets` parses both forms of the side-data keys (as built).
2. Joins of four whole clips into MKV, MP4 and MOV pass. A clip with changed end padding fails; a later section losing its skip passes; a section's last packet lengthened to one full frame passes, and lengthened to anything else fails (#108).
3. Three trimmed sections, H.264 and HEVC, into MKV, MP4 and MOV pass. For MP4 and MOV each staged part has `max(2, ceil(S / frame))` packets before the cut and its last packet starts before its last picture ends. For MKV the first part has `ceil(S / frame)` and later parts 1.
4. HEVC from MP4 joins with MKVToolNix (assert the log line). In the MP4 and MOV outputs no keyframe has in-band setup data, **and the video packets, hashed without any filter, equal the sources' own** for the x265 fixtures whose packets carry no SEI. A fixture whose packets carry SEI of their own keeps the copy and logs it (if x265 cannot be made to produce one, monkeypatch `sei_packet_count`).
5. **Sound position**, for every MP4 and MOV case below, at 3 ms, 30 ms, 0.5 s, 1 s and 0.25 s before each section's end: Apple within 2 samples, FFmpeg by time within 1 ms, and check 3b passes. Cases: H.264 + AAC 48 kHz and HEVC 23.976 fps + AAC 44.1 kHz, whole (4 clips) and trimmed (3 sections), FFmpeg AAC and Apple AAC, MP4 sources into MP4 and MOV, and FFmpeg-written MKV sources into MP4 (#108). MKV outputs: within 2 ms by time, as built.
6. **Apple check** as built (`tools/applecheck.swift`): every section's pictures identical to the source's.
7. **#107 in MKV:** Apple-AAC trimmed sections joined into MKV; section 1's sound matches the source from 0.5 ms (by time).
8. **Refusals and level 3:** the 0.2 s short-sound fixture into MP4 stops with notice I naming that clip (nothing published); whole AC-3 clips into MP4 publish the plain export with drift at most 1 ms; a monkeypatched check failure publishes the plain export with notice H when its measured drift is small and stops with notice I when it is large; `plain_export_drift` equals the measured unedited lags of (b) within 0.5 ms on the E14 joins.
9. Planner unit tests on hand-made facts: whole 1024-skip clips switch exactly at `T_k`; Apple's 2112 switches 64 samples early; a trimmed section switches at the latest boundary at or before `p_k`; a section whose sound is 4 ms short is covered by its padding; a gap larger than the neighbours' coded sound raises with the plain-words reason.

### 4.11 Choosing the method for each cut, and re-compression in MP4 and MOV (D-050, E15)

**The candidates for a cut.** There is no method at all when the cut is on a keyframe (D-040). Otherwise:

| Method | Outputs | Can be used when | Players (measured) | Cost |
|---|---|---|---|---|
| Lossless re-compression | MKV, MP4, MOV | HEVC 8 or 10-bit 4:2:0, progressive, single-layer; the section reaches the next keyframe; FFmpeg with libx265 and MKVToolNix present; not Dolby Vision until #74; run pictures carry no SEI or RPU until step 7 is built | MKV (E4): exact in FFmpeg, VLC and mpv. MP4 and MOV (E15): exact in AVFoundation, FFmpeg software and VideoToolbox, and VLC software. VLC hardware jitter as on untouched video. TVs untested. | Encoding time (about 5 pictures a second at 2792×2160 with `veryfast`, E11); about 0.2 of the raw picture size for each re-compressed picture; the run is marked level 8.5 |
| Hidden lead-in | MP4, MOV | H.264 or HEVC; any profile, bit depth or HDR; not Dolby Vision until #74; H.264 with B-frames only when chosen in the setting or the section's menu, until the QuickTime check (notice K) | Exact in AVFoundation and FFmpeg-based players with the decode-delay rule (E17 c). VLC shows about one hidden picture at each join (E6). AVFoundation's reader stalled on 12 of 99 decodes of H.264 B-frame lead-in joins (E17 h). | None: no packet changes |
| Keyframe start | all | always | the section starts M pictures early | none |

**Automatic (the default).** For each cut that is not on a keyframe:

1. **MKV:** use re-compression when it can be used (D-047); otherwise start at the keyframe.
2. **MP4 and MOV:** use re-compression when it can be used and the run is within the limits; otherwise a hidden lead-in when it can be used; otherwise start at the keyframe. Re-compression comes first because D-038 asks for the best supported method, and E15 shows it exact in more of the common players than a lead-in (VLC 3 shows a hidden picture at a lead-in join, E6). **Since E17:** a lead-in is exact in FFmpeg-based players too (decode-delay rule, 4.12), so for HEVC the choice between the two is about VLC and cost, not FFmpeg. **H.264 with B-frames gets a keyframe start (notice K)** until the QuickTime Player check in run plan section 6 is done (E17 h); H.264 without B-frames gets a lead-in.
3. **Limits** for re-compression in MP4 and MOV. The run must be at most 250 pictures, and the space it is estimated to need (4.7) at most 2 GB; beyond either, the cut uses a lead-in. These are named constants in `exact_starts.py`. MKV keeps its D-047 rule and has no limit, because it has no lead-in to fall back to.

**The user can change the choice** (the owner's rule that preferences become settings with a safe default; D-049 follows the same pattern):

- **Settings → Joining, "Exact starts in MP4 and MOV":**
  - Automatic (recommended, the default);
  - Prefer hidden lead-in (no re-encoding; exact in Apple's players);
  - Prefer re-compression (exact in more players; slower and larger);
  - Always start at a keyframe.
- **Settings → Joining, "Exact starts in MKV":** Automatic (recommended, the default; D-047) or Always start at a keyframe. D-047 rules out only a setting that is **off** by default.
- **For one section**, in the trim player: a "Start method" menu, which offers Automatic and the methods that can be used for that cut, each with its one-line player note. The choice goes into the job as `trims[i].method`. The worker uses it when it is possible, and otherwise takes the next method in the chain with notice E.
- Stored values: absent means Automatic, so existing users get the default.

**What the trim player says.** Each line names the method, what it costs and where it plays exactly:

- **Re-compression:** "Frame N is not a keyframe. The join re-compresses frames N to P (M frames) without any loss of quality and copies the rest. It plays exactly in Apple's players, VLC and IINA. This adds about X MB and a short encoding step. Some TVs may not play the re-compressed frames smoothly."
- **Lead-in:** the existing text, with the player note: "Exact in Apple's players, and in tests with FFmpeg, which players such as IINA are built on. VLC may show a frame of the hidden part at the join." For H.264 with B-frames chosen by hand, add notice K's caution.
- **Keyframe start, because of a setting:** "Starts at keyframe K (M frames early), as set in Settings."

The run log names the method used for each section, why Automatic chose it, and every fallback with its reason.

**How re-compression is built for MP4 and MOV.**

- The section is staged exactly as for MKV (4.3.1 to 4.3.5, 4.3.7). The joined MKV is checked as for MKV (4.3.6), then exported by `remux(..., apple_hevc=True)` as `hvc1`.
- The run's own VPS, SPS and PPS stay in-band. The setup-data removal of 4.10.5 is skipped for any join with a re-compressed section.
- The `hvcC` completeness marks are cleared with the existing `hevc_setup_without_completeness`, as the app already does for joins whose setup data changes inside the video (#73).
- Strictly, the standard (ISO/IEC 14496-15) expects `hev1` when setup data changes inside the video. Apple's frameworks cannot decode `hev1` (E3, E15), so `hvc1` is used deliberately, as since build 61. The decision record for this design says so.
- Then 4.10.5 runs: the re-compressed section has a lead-in of 0, and its first shown picture is the first run picture.

**Run-time checks for MP4 and MOV, besides 4.3.7.** Any failure falls back down the chain: a lead-in, then a keyframe start (4.4, level 2).

1. The export decoded by FFmpeg (software), from the first run picture to the first keyframe after the run, has the source's picture hashes. Compare with `framemd5` as in 4.3.7.
2. `setup_coverage` of the export finds the run's setup data at the run's first picture, and the source's at the keyframe after it.
3. **The Apple check.** The worker runs the bundled helper `apple-decode-check`, built from P02's `tools/applecheck.swift` and shipped in the app like `pgs_ocr`. It decodes the same pictures with AVFoundation and compares them with the source's pictures decoded the same way. If the helper is missing (a run from source), log that the Apple check was skipped. This also closes #72's "Joined HEVC is not checked for Apple decoding".

**Tests** (in step 5b of section 5):

- HEVC 8-bit and 10-bit (10-bit was not yet tested in this layout), MP4 and MOV, three sections;
- every picture identical in FFmpeg software, VideoToolbox forced, and the Apple check;
- exact seeks into a run (AVFoundation), as in E15;
- the setting and override paths: Prefer lead-in gives edit lists and no run; Always keyframe gives neither;
- the chain re-compression, then lead-in, then keyframe, with a monkeypatched check failure at each stage.

### 4.12 The sound-led layout for MP4 and MOV joins (E17; replaces the sound edits and level 3 of 4.10.5)

**The rule in plain words.** Sound is never cut at a join. Each sound track plays as one continuous run, with a single edit that only skips the first section's start-up samples. Each section's pictures are placed at the moment its own sound reaches them in that run. Where the sound of the section before runs on (its end padding, then the next section's start-up packets and any sound kept from just before a cut), the section before keeps its last picture on screen until then. The video's decode times are rebuilt so that every video edit has the same decode delay. Measured (E17 d): in step to within 0.05 ms in AVFoundation, in FFmpeg by timestamps and in FFmpeg played as one run, for AAC from FFmpeg and Apple, AC-3, E-AC-3, PCM and MP3, whole, trimmed and with lead-ins. MKV joins already behave this way (MKVToolNix holds the picture while start-up sound plays, E14 b), so the two containers now agree.

**What the user notices.** At each join the last picture of the earlier section stays on screen a little longer: 0 to 76 ms in the cases measured (about 0 to 2 pictures at 30 fps), while the end of its sound and the next section's start-up sound play. At a join after a cut, that time can include up to about two sound frames of the next clip's own sound from just before the cut. Nothing is re-encoded or lost; the joined file is slightly longer than the sum of the sections.

**Where it runs.** In `line_up_join_sound` (renamed `lay_out_join` if the builder prefers), after the export and recording details, on every MP4 or MOV join of two or more sections, with or without lead-ins. It replaces `join_edit_sections` + `write_join_edits` + `keep_plain_export` for those joins. A single section keeps today's path.

**Section facts** (from `verify_join_packets` and `section_facts`, as built, plus):

- video: packet count, lead-in pictures, `length` L_k (first shown picture to the end of the last, from the source's own times, as built);
- each sound track: packets n, samples per packet `frame`, `lead` λ (first kept packet's time minus the first shown picture's time, source's own times, as built), `cut`.
- **Samples per packet**, by codec: AAC, MP3, MP2, AC-3, E-AC-3 and DTS have a fixed frame: read it with `sound_frame_length` (16 decoded frames must agree; for AC-3 and E-AC-3, `ac3_frame_length`'s check of every packet); PCM: one sample per packet, so n is the sample count from packet sizes. Anything else (ALAC, FLAC, Opus, Vorbis, TrueHD and the rest, none measured) stops the join before the export with notice I ("clip N has (codec) sound, which this app cannot yet line up in MP4 or MOV").

**Positions.** For each sound track j, in exact fractions of its own sample rate: `M_k` = the sum of `n × frame` over the sections before k; `p_k = M_k − λ_k × rate`, the sample that belongs with section k's first shown picture; `R_k = M_k + frame` when `cut`, otherwise `M_k`. The track's natural step at join k is `S_jk = (p_(k+1) − p_k) / rate` seconds.

**Section starts.** `T_0 = 0`; `T_(k+1) = T_k + step_k`, where

```
step_k = max(L_k, min(min over tracks j of S_jk, L_k + HOLD_LIMIT))      # HOLD_LIMIT = 0.1 s, a named constant
```

Add the steps as exact fractions and round each `T_k` once, to the video's timescale (rounding them one by one drifts; seen in E17 f). If `min_j S_jk < L_k` by more than one video tick, a sound track would have a gap: stop before writing anything, with notice I ("the sound of clip N (name) stops X ms before its pictures do", X from the shortfall).

**Amended 1 December 2026 (D-064, #142).** The gap refusal below was too strict: whole clips at 29.97, 23.976 and 59.94 pictures a second commonly hold sound 4 ms shorter than their pictures. Where the shortfall is less than the time the section's last picture is shown (with 1 ms left over), `step_k = min_j S_jk`: that picture ends early, none is dropped, and the sound runs on without drift. A next section whose sound starts late, with the earlier sound covering its pictures, is still refused.

**Sound tracks.** A track whose `(p_k − p_0) / rate` equals `T_k` within 1 ms for every k **runs**: its `stts` is one entry `(total packets, frame)` (PCM: `(samples, 1)`), and it has one edit, `media_time = round(p_0)`, lasting to the end of the video or of its coded sound, whichever is first. If `round(p_0) < R_0` (sound starts after the first picture), write one empty edit first, as 4.10.5 allowed. Any other track runs longer than the layout at some join (a second track of another codec, E17 f, or a hold capped by `HOLD_LIMIT`): if it is AAC, give it 4.10.5's aligned per-section edits against these `T_k`, with one change: the candidates for the switch run from `R_k` up to `p_k` (the "at most one packet from before the cut" condition is dropped, because the picture is held), and show notice J; any other codec stops with notice I ("…the (codec) sound of clip N runs X ms past its pictures, which this app cannot yet line up in MP4 or MOV").

**Video edits.** One edit per section: `media_time` = the media display time of its first shown picture (after any lead-in), `duration E_k = T_(k+1) − T_k` (the last section: `L_k`). Then merge edits that are contiguous in the media (edit k+1 starts where edit k's media ends); with no lead-ins this leaves one edit, so a plain join is an ordinary one-edit file.

**Decode times (the decode-delay rule).** FFmpeg presents edit k at `T_k + (m_k − d_k) − (m_0 − d_0)` (E17 a; `mov_fix_index`), so `m_k − d_k` must be the same constant G for every edit. For each section k, from the export's own `stts` and `ctts`:

```
c   = display times of its packets, in decode order          # media ticks
s   = sorted(c)
fe  = first packet in decode order with c[fe] >= m_k           # m_k = the section's edit media time
eps_k = m_k - s[fe]                                             # 0 for a section without lead-in
r_k   = max(s[i] - c[i])                                        # how far display order runs ahead of decode order
G     = max over sections of (eps_k + r_k)
new decode time d_i = s[i] - (G - eps_k) + O_k                 # O_k: the section's media offset
ctts_i = c_i + O_k - d_i                                        # never negative, so ctts version 0
```

Choose `O_k` so that: section k's media starts where edit k−1's media ends when section k has no lead-in (so the edits merge); otherwise just after it; and decode times strictly increase across the join (move `O_k` later when needed; the edits then stay separate, which is correct). The gap in the media between the last shown picture of section k−1 and the next section is the hold: it is the `stts` duration of the last packet of section k−1 in decode order, so the last picture is shown longer, in every reader. The last packet of the file gets the usual picture duration. Only `stts`, `ctts` and the edits change; every packet stays where and what it is.

**Other tables.** True sound durations as built. AAC keeps its `roll` sample group (`sgpd` and `sbgp`) covering every packet: without it AVFoundation played sound 44 ms early (E17 g); FFmpeg's export writes it, so keep it as it is and check its sample count. Text and chapter tracks are re-timed by 4.5.3 against these `T_k`: a chapter or subtitle that ended at the old join ends at `T_(k+1)`, over the hold (chapter gaps closed as in D-057). `mvhd`, `tkhd` and `mdhd` durations follow.

**The export's start-offset check.** `remux` refuses an export whose track start offsets differ from the joined MKV's. For MP4 and MOV joins of two or more sections, apply it to video only: 4.12 sets each sound track's start from the sources' own facts and check 4 proves it. This is what turns #129's "Track 2 start offset changed" into a correct file (MP3) or notice I. For the same reason the joined-MKV check (4.10.2) may accept a lost start skip or end padding on any section of a sound track, when the output is MP4 or MOV and the track is one 4.12 accepts; it still compares every packet's time and content. MKV output keeps 4.10.2 as it is.

**Checks** (from the written file, separately from the plan; replace 4.10.5's check 3):

1. Packets unchanged: every sample's size and data, as built (check 1), and the AAC `sbgp` sample count equals the track's packet count.
2. Decode delay: for every video edit, `m_k − d_k = G` exactly, from the written tables; and `ctts` has no negative value.
3. **What FFmpeg shows** (the check R2 found missing): read the video packets with edit lists (`ffprobe -show_packets`, as check 3b does); for each section, the smallest `pts` among its packets (by sample number) that are not marked discarded equals `T_k` within 1 ms. Keep 3b's multiset check of presented pictures.
4. Sound placement, from the written tables: for every sound track and section, the presentation time at which sample `p_k` plays equals `T_k` within 1 ms; a track that runs has exactly one non-empty edit and an `stts` of whole frames.
5. The Apple check (4.11 point 3) where the helper is bundled, with a time limit of 60 s; a stall counts as a failure (E17 h).

**When something fails.** A lead-in section whose check 3 or 5 fails is planned again with its lead-in pictures shown (a keyframe start), with notice E; if that also fails, or anything else fails, stop the join, publish nothing, and show notice I with the failed check in plain words. No plain export is published any more (notice H withdrawn), because the plain export is the file R2 measured late in FFmpeg-based players.

**Log and guide.** Log once: "At each join the last picture of the section before stays on screen for up to N ms while its sound ends and the next section's sound starts. Sound and pictures stay in step." (N the largest hold, rounded up.) The guide's Joining topic, "Sound at join points": in MP4 and MOV the app keeps the sound in step by moving the pictures, not by cutting the sound, so at each join the earlier picture may stay a moment longer (up to about a tenth of a second); MKV does the same. A clip whose sound stops early, or sound the app cannot line up, makes the join stop and suggests MKV. Remove the guide's AC-3 half-picture rule and anything claiming that only Apple's players keep the sound in step.

**Tests** (`tests/test_joining.py`, `tests/test_mp4_edits.py`; fixtures from `media_fixtures` as now, plus MP3, E-AC-3 and PCM-in-MOV variants and one clip with AAC + AC-3; the burst signal of E17 may replace sample matching where it is simpler):

1. Planner unit tests on hand-made facts: steps and holds for FFmpeg AAC (32 ms whole at 48 kHz), Apple AAC (75 ms), AC-3 (0 ms whole); rounding once (three sections of 2.048 s land on 4.096 exactly); the gap refusal; `HOLD_LIMIT` capping; two tracks of different steps (AC-3 runs, AAC edited); the decode-delay rule on a hand-made B-frame section with a lead-in (`eps`, `r`, `G`, no negative `ctts`, increasing decode times, merged edits without lead-ins).
2. For each case below, into MP4 (and MOV where named): AVFoundation section starts at `T_k` and sound within 2 samples; FFmpeg picture `pts` at `T_k` within 1 ms; FFmpeg sound by timestamps and as one run within 1 ms; checks 1 to 4 pass. Cases: H.264 + AAC 48 kHz whole and trimmed; HEVC + AAC 44.1 kHz whole and trimmed (MOV); Apple AAC whole; AC-3 whole and trimmed (MP4 and MOV); E-AC-3 whole; PCM in MOV whole and trimmed; MP3 whole and trimmed (FFmpeg only; three packets before the cut); FFmpeg-written MKV sources into MP4 (#108).
3. AAC + AC-3: notice J names the AAC track; AVFoundation and FFmpeg by timestamps within 1 ms on the first track; then the same with the tracks' order swapped.
4. The 0.2 s short-sound fixture stops with notice I naming the clip, before export; nothing is published.
5. #129: whole MP3 clips into MP4 and MOV are saved and pass test 2; no "start offset changed" message.
6. Regression for R2: a join whose export has unequal decode delays (the R2 fixture, or a monkeypatched `ctts`) comes out with check 2 and 3 passing; the same file without the rebuild fails check 3.
7. Lead-ins (with P08): HEVC with B-frames and H.264 without B-frames, lead-ins in sections 2 and 3 after a whole section 1: test 2's checks, and no hidden picture presented by FFmpeg or AVFoundation.

---

#### As built (P04c, 1 December 2026; not reviewed)

Where the code differs from the text above, and why. Reviewers: these are the points to judge.

1. **Check 5 (Apple) is not built**: no Apple check helper is bundled yet (package P11b, #138). The tests run `tools/applecheck.swift` instead.
2. **The keyframe retry of a failed lead-in is not built** (package P08). The writer cannot do it alone: showing the hidden pictures needs the section's sound cut from the keyframe, so the join has to be cut again (#138).
3. **`plan_exact_start` still keeps a lead-in section's sound from the keyframe.** 4.12 needs it from the chosen picture (kept packets before it as usual); from the keyframe it overruns the hold. P08 has to change it. The tests and the owner's two test joins cut it that way themselves (#138).
4. **A single section** keeps its earlier path, including publishing the export when it is within half a picture. The run plan also says `keep_plain_export` and `plain_join_measure` go; what a single section needs of them is `keep_single_section`. The extra packets before a cut for sound other than AAC apply only to joins of two or more sections.
5. **Packets marked to be skipped.** For AC-3 and E-AC-3, FFmpeg marks a packet before the first edit by a skip count on the stream's first packet, not as discarded. The check of what plays counts that (`_heard`).
6. **Chapters** use their own clock: a time within 1 ms before a section's start counts as that start, so that a chapter starting there moves over the hold.
7. **A late start** is reported as such ("the sound of clip N starts X ms after its pictures do"); other shortfalls use "stops X ms before".
8. **Notice J is in the Run Log only.** The join check cannot know whether a track will run longer without reading every packet, and its earlier warning was no longer true, so it was removed.
9. **A longer AAC track's first frame after a join** came out silent or damaged in FFmpeg reading by timestamps (E17 e), whole clips included. Sound is in step; notice J does not mention it (#139).
10. **Limits measured:** cut MP3 sections at 32 kHz overran by 24 ms past the hold and were refused (#137). MP2 sound did not get through: from MP4 sources FFmpeg names it MP3 and the part check refuses it; from MKV sources it reaches MOV, but the MP4 export refuses it ("changed its codec name") (#140). PCM was also saved and measured in step in MP4.
11. **MKVToolNix joins** of whole MP3 and of PCM clips fail the joined-MKV check and fall back to FFmpeg's joining, whose result passes every check.

#### As built (P08, 1 December 2026; not reviewed)

Lead-ins are on for MP4 and MOV (D-065). Where the build differs from the design above, for reviewers to judge:

1. **HEVC with B-frames starts at the keyframe too** (notice K, which now names the codec), not only H.264. AVFoundation's reader stalled on up to 17 of 40 full decodes of some HEVC lead-in joins (10 hidden pictures; 2 of 20 with 5; none with 1, 3, 6, 7, 11 or 13), and never on the plain export of the same packets, on keyframe joins, or on 144 decodes of lead-ins without B-frames. This contradicts E17 h's "no stall with HEVC". Waiting for the owner (#147). The section 2 rows that give HEVC a lead-in apply to video without B-frames only. Re-compression is not built, so MKV starts at the keyframe, and so do HEVC cuts that 4.11 would re-compress. (Since P11b, in MP4 and MOV such HEVC is re-compressed, B-frames or not: "As built (P11b and P11c)".)
2. **A lead-in section's sound is cut from the chosen picture** (4.12), with the usual packets kept before it.
3. **Check 6** compares FFmpeg's decode of the new file around every section start with the same pictures decoded from the **parts the join was made from**, not from the plain export: in the plain export of an open-group HEVC join FFmpeg shows the next section's keyframe out of place (#72). It seeks a second before the hidden pictures and decodes into the section, because a seek to the last pictures before a lead-in lands in the next section (#148).
4. **Check 5** is built: `src/apple_decode_check.swift`, bundled as `AppleDecodeCheck`, with a 60 s limit for each run. It compares up to 60 pictures from each hidden start with AVFoundation's decode of the plain export (Apple cannot read the Matroska parts), and begins reading a second early. It is not run for sections that hide nothing. A run from source has no helper, and the Run Log says the check was skipped. **It cannot be relied on to catch a stall**: reads beginning at the join caught none in 60 on a file that stalled in full decodes, and reads beginning a second earlier caught 5 of 30.
5. **Fallback** (4.4, 4.12): a lead-in cut that fails starts that clip at its keyframe. Any other failure of a join that holds a lead-in, from cutting to the checks of the finished file, makes the whole join again once with every such section at its keyframe, with notice E. This is wider than 4.12's "check 3 or 5": a join that worked before lead-ins must not stop because of one. A second failure publishes nothing. A Stop is never retried.
6. **No lead-in** where the join converts sound, adds a silent track to the clip, or the clip has sound the layout cannot place (notice L, new; #149), or where HEVC carries Dolby Vision units in its first ten seconds (notice F).
7. **A single trimmed section** with a lead-in is placed by the layout writer, with any sound it can place, not only AAC.
8. **Chapters:** the chapter under way at the chosen picture is written from the section's keyframe, and the layout moves every time in the hidden stretch to the section's start.
9. **The trim player (4.6, P09)** has no `recompress` case, since joins make none: its `StartMethod` is copy, lead-in or keyframe. It cannot see track pairing, or Dolby Vision that only the video data shows; the join check and the join report those.
10. **Notice texts:** "Choose MP4 or MOV for an exact start" is added to MKV notices only where MP4 or MOV would start that section exactly. MKV HEVC starts say that exact starts in MKV are not available yet (until P11).

#### As built (P10 and P11, 1 December 2026; not reviewed)

Re-compression is on for MKV (D-071): `src/exact_sections.py` puts a section together (4.3.4) and checks it (4.3.7), and joins use it. Where the build differs from the text above, for reviewers to judge:

1. **FFmpeg, not MKVToolNix, writes the finished section** (4.3.4 step 6). MKVToolNix, given the sound to combine, wrote new sound times up to 1.7 ms from the source's. MKVToolNix still joins the video's three pieces; FFmpeg then puts that video and the FFmpeg-cut other tracks into the section, as it writes every other section. Track order is the source's.
2. **The end-of-sequence unit** of 4.3.3 step 5 is added by `lossless.py` now, since the copied keyframe after the run needs it before P12.
3. **Where MKVToolNix placed the copied pictures** (step 4): in every test here it put them exactly, not a picture late; the measure-and-correct step is built and tested by its own check only.
4. **What is refused until P12** (D-071): any message on a run picture other than those in 4.3.3's skipped list; Dolby units; unit types 41 to 63; a second video layer (such as spatial video's other eye); container side data on run packets; and, on the keyframe before the run, messages 45, 47, 137, 144, 147, 148 and 149 inside the video. HDR10 sources that carry mastering details in their keyframes therefore start at the keyframe. Settings held only in the track header are kept with it. The join check reads the same and forecasts the keyframe start.
5. **Sound that MKVToolNix does not append** (new notice M): PCM, FLAC and Vorbis sound anywhere in the join, and a conversion to PCM, give a keyframe start from the outset. Measured with MKVToolNix 103: those joins fail its packet check, and FFmpeg may not take a re-compressed start. Other codecs that fail fall back at level 2.
6. **Section check:** the source is decoded again from one keyframe earlier than for the encode (from the start if that fails). Pictures are compared from the chosen one to the keyframe after the first copied keyframe. Copied video packets are compared with the checked tail, whose keyframes carry setup data; their times, and sound and text times, with the source's (2 ms for sound and text). P12 adds the comparison of per-picture data (see "As built (P12)").
7. **Orientation** (step 7): projection settings of an MKV source are compared and rewritten with `mkvpropedit` only if lost; no test needed the rewrite. The track description comparison covers orientation for every source.
8. **Timing correction** (4.3.6): offsets of 2 ms or less count as rounding and are not corrected. The measure compares each part's median movement of pictures and sound.
9. **Fallback level 2** also catches `OSError` and `CalledProcessError`, from staging onwards and in the stages after the appended file (chapters, language codes), as #146 point 3 asked. Failures before staging (pairing, sound conversion) end the join as before.
10. **Trim player:** its re-compression message has no size estimate (4.6); the join check's entry gives `extraBytes`. The app does not show the figure.
11. **Space** (4.7): for a join with a re-compressed start, the new pictures' estimate, four more copies of each such section, and one of each whole clip.
12. **Progress:** a line before and after each encode; no percentage inside it.
13. **Transport streams** are not accepted by Joining, so their only tests are of the lossless run (`test_lossless.py`).
14. **Wording of point 5 (#169 point 5, 1 December 2026):** the text of point 5 and D-071 says "a conversion to PCM". The code treats the join's whole lossless-audio conversion choice ("Convert to lossless PCM") as the obstacle whenever it is chosen, whether or not a track of a given clip is actually changed, and whatever format that conversion writes. Converting sound to match another clip (`convertAudioTo` a clip number) is not counted. This note, not an edit of D-071, is the record.


#### As built (P11b and P11c, 1 December 2026; not reviewed)

Re-compression is on for MP4 and MOV (D-072), with the method chain and the settings. Where the build differs from 4.11:

1. **Rules** (`choose_start_method`): for HEVC in MP4 and MOV, Automatic takes re-compression, then a hidden lead-in, then the keyframe start. Re-compression is refused, and the reason is logged as "a re-compressed start was not used, because...", where the video is not 8 or 10-bit 4:2:0 progressive, the run ends the section, the lead-in's own obstacles hold (a converted or silent sound track, sound that cannot be lined up, PCM after the first section: re-compression relies on the same sound layout, so this is deliberately cautious), MKVToolNix cannot append the sound (notice M's reasons), tracks are paired in another order, FFmpeg lacks x265 or MKVToolNix is missing, the run is over 250 pictures, or its estimated room is over 2 GB (4.7's estimate, `run_bytes`). Notice K (B-frames) stops only the lead-in: a re-compressed start hides nothing, so HEVC with B-frames is re-compressed. That is the design's own reading of K but it has been measured here on generated clips only.
2. **Settings and choices**: the job carries `exactStarts` (`mp4`, `mkv`) and `trims[i].method`; values `automatic`, `lead-in`, `recompress`, `keyframe`, and a missing value means `automatic`. `start_preference` reads them. A method that cannot be used gives way to the next (re-compression, lead-in, keyframe); for MKV a lead-in or re-compression request acts as Automatic. "Prefer re-compression" ignores the 250-picture and 2 GB limits. New notice **S**: the user asked for a keyframe start. Swift: `StartChoice` and the Start method menu in `TrimPlayer.swift`, and Settings → Joining (`JoiningSettings`). The player's rules match the worker's by a test (`test_trim_player.py`), including new rows for the choices and for size. The new Swift was type-checked and the table compared; the app was not launched or clicked.
3. **The chain** (`give_way`): level 1 gives a clip whose cut fails the next method (re-compression to its lead-in where it has one, else the keyframe start), each cut in a new folder. Level 2 makes the whole join again: sections with a re-compressed start give way one step; where none has one, every hidden lead-in gives way to its keyframe start. A join can therefore be made up to three times (re-compressed, lead-in, keyframe). `explained_by_leading` no longer rewords a failure while any exact start is in use (#169 point 1).
4. **Export** (4.11, how it is built): no change to `remux`. A join with a re-compressed section already has setup data on some keyframes of its own, so the added setup is kept and `hvc1` is written with the setup data in the video. The sound-led layout (4.12) places the sections; a single re-compressed section is laid out the same way.
5. **Checks** (`check_recompressions`, after the layout is written; a failure removes the new file and gives way to the next method): (1) FFmpeg in software decodes the run and the first three pictures copied after it from the new file, and they equal the pictures of the section it was joined from, which was compared with the source (4.3.7). (2) Every keyframe of the exported file carries its VPS, SPS and PPS (`setup_is_complete`); this covers the run's first picture and the keyframe after it. (3) Apple's decoder, through the bundled helper (`AppleDecodeCheck`), shows the run and the first three copied pictures as it shows the same pictures from the **source's own packets**, which the check first copies by stream copy into a small MP4 beside the staged files, because Apple cannot read an MKV source. Where the helper is missing the check is skipped and the Run Log says so. A stall (60 seconds) is a failure.
6. **Section check:** the check of the picture times in the section (4.3.7) now compares steps from the first picture, because FFmpeg moves all times by the same amount where sound is kept from before the first picture, as MP4 and MOV cuts do.
7. **Tested** (`tests/test_recompression_mp4.py`, generated 320x180 clips): 8-bit and 10-bit, MP4 and MOV outputs, from MP4 and MKV sources, three sections with B-frames; every picture hash and time against the source, the sound packets as a run of the source's and where they sit against the pictures, and Apple's decoder's pictures against its pictures of the sources' own files. One section alone. A forced failure of the check giving a lead-in and then a keyframe start, and keyframe start directly for video with B-frames; a failing cut giving a lead-in; Stop in the checks and Stop in the middle of the encoding (a real signal) leaving nothing; the settings and one section's own choice; the 250-picture limit. FFmpeg decoding with VideoToolbox forced gave the same pictures as software for both bit depths (measured once, not a test).
8. **Not done or not tested:** playback, QuickTime Player, VLC, IINA, real recordings, 4K and long runs in this layout, HDR in this layout, hardware players, the app clicked. Per-picture data was still refused at this point; P12 (below) copies it. Settings for picture-shape changes (D-049, P32 and P33) are separate packages and are not built here.

#### As built (P12, 1 December 2026; not reviewed)

Per-picture data is copied (D-073). Where the build differs from 4.3.3:

1. **Source reading** (`lossless.read_source`): one window of the source's packets from the keyframe before the run to eight pictures past the keyframe after it. Per run picture, the units are taken as stored; the keyframe's lasting messages (45, 47, 137, 144, 147, 148, 149, all of `LASTING_SEI`, not only the five of step 4) are copied onto the first new picture unless that picture carries a message of the same kind itself. A lasting message on any other picture between the keyframe and the chosen one makes the run refuse ("a message about the whole sequence that changes partway"), since copying only the keyframe's would be wrong.
2. **Copy** (`copy_picture_metadata`): the encoder's file is cut into pictures by the first-slice flag (every encoder picture here has one slice). All SEI and unit-62 units the encoder wrote are dropped. Parameter sets and any access unit delimiter stay in front. Then come the copied prefix messages, the slices, the copied suffix messages and Dolby Vision units in the source's own order. A unit is copied byte for byte unless some of its messages are skipped (the unchanged list: 0, 1, 6, 129, 130, 132, 133), in which case it is rebuilt from the kept messages with their bytes unchanged (`sei_unit`). The end-of-sequence unit is added after the copy and the hash check, as before.
3. **Checks.** (a) `verify_copy` reads the rewritten file again: each picture's SEI and Dolby units must equal what was put in. (b) The picture-hash proof now runs on the rewritten file. (c) `exact_sections._check_metadata` reads the source again on its own and compares, for the first re-compressed pictures of the finished section, each picture's messages (kind, payload and prefix or suffix place) and Dolby unit hashes with the source's, plus the keyframe's lasting messages on the first. This is independent of the copy's own bookkeeping; a test makes the copy drop data and the section check catches it.
4. **Still refused** (keyframe start, with the reason): a second video layer, Dolby Vision type 63 units, any other unit type from 41 to 63, data the container keeps beside the packet, unreadable messages, and the case in point 1. Dolby Vision type 62 units are copied by the code but refused while `lossless.DOLBY_COPY` is false (#74); notice F stays in `choose_start_method`. The test turns both switches on and checks the copied units.
5. **Message wording:** "…carry data that cannot be copied: …" (the word "yet" is gone, since some cases are permanent).
6. **Tested** (`tests/test_picture_metadata.py`, generated 320x180 HEVC with B-frames and open GOPs): captions and time codes on every picture, a suffix message, mastering display, light levels and orientation on every keyframe (MKV, MP4 and MOV outputs); a first picture that carries its own light levels; x265's own HDR10 settings; HDR10+ made with `hdr10plus_tool inject` and read back from the joined file with `hdr10plus_tool extract` (every AverageRGB equal in order); Dolby Vision RPU made with `dovi_tool generate` and `inject-rpu`, copied with the switch on, refused with it off; refusals for unit type 48, a lasting message partway and Dolby; a copy that drops data, caught by the section check; message take-apart and rebuild with emulation prevention. Every output's pictures were compared with FFmpeg's hashes.
7. **Not tested:** real HDR10+, Dolby Vision or HDR10 recordings; a real second video layer (MKVToolNix drops one from a generated file, so only `carried_data` is tested on one); data that sits in MP4 or MKV side tables only (refused); transport-stream sources; playback and any player's use of the data; 4K and long runs. Whether FFmpeg and Apple's decoder in an MP4 or MOV result use the copied HDR data was not measured beyond FFmpeg's reading of the mastering and light-level side data on the first new picture in an MKV test.

---

**After the P12 review (D-076, #171 finding 1 and minor 1, 2 and 4).** The run now refuses when the keyframe, or a picture between it and the run, carries a message kind that is not per-picture (2, 3, 4, 5, 136), lasting (the seven of point 1) or skipped on purpose (0, 1, 6, 128 to 134, 139, 145, 146): `unknown_data`. A lasting message before the run refuses only when it differs from the keyframe's. A copied unit gets the second header byte 1. Tested with 142 and 150 on every keyframe (refused, with both kinds named, keyframe start); the identical-message case and a real film-grain or projection recording were not tested.

**Dolby Vision switched on (D-077, #74).** `lossless.DOLBY_COPY` is true, and the Dolby Vision row and notice F are gone from `choose_start_method` and `startMethod` (so `dolby` is no longer an argument, and `dolby_in_pictures` is deleted); the table in section 2 and points 1 to 4 of 4.4 that name notice F no longer apply, and the lead-in no longer skips Dolby Vision. Cause of the MOV refusal: FFmpeg's MOV writer drops the Dolby Vision configuration box that its MP4 writer keeps, so `remux` writes it from the source's record (`dovi_records`, `hdr_metadata.set_mp4_dovi_boxes`, as HDR conversion already did). The reported "real RPU data fails the joined-MKV check" was not reproduced: whole joins and exact starts of generated profile 8.1 clips (a different data block for each shot) and profile 5 clips passed in MKV, MP4 and MOV, from MKV and MP4 sources; per-picture data equal; the configuration record kept; `dovi_tool extract-rpu` reads the result. Not tested: real Dolby Vision recordings, profile 7 or 8.4, a real second layer, hidden lead-ins of Dolby Vision video, playback.

#### As built (P13, 1 December 2026; not reviewed)

Where the build differs from 4.7 to 4.9:

1. **Space (4.7)** was built earlier, in `run_join_job`, not as `exact_start_bytes`: `recompression_bytes` (`exact_starts.run_bytes`) plus four times the section's size for a re-compressed start, one more output size for a lead-in, and one more copy of every whole clip that may be completed with setup data. The join check reports it in `starts[].extraBytes`. New test `test_not_enough_room_stops_a_join_before_anything_is_made` (disk space patched to 1 byte: nothing is made, no staging left; with room, the same join is made) and `test_the_estimate_counts_a_re_compressed_start`. The numbers were not measured against a real full disk.
2. **Stop (4.8)** needed no new code; the tests exist (`test_stop_during_encoding_ends_the_encoder_and_leaves_nothing` for MKV, `test_stop_during_encoding_in_mp4_ends_the_encoder_and_leaves_nothing`, and the stop tests in the checks).
3. **Reasons for a method not used (#170 point 5):** `choose_start_method` returns `preference_note` when "Prefer hidden lead-in" meets video with B-frames (re-compression is used) and when "Prefer re-compression" meets H.264 (a lead-in is used); `join_start_choices` logs it. Test `test_a_preference_that_cannot_be_used_says_why`.
4. **Long runs (#170 point 6):** not capped, but Apple's decoder is now given 60 seconds plus 0.25 second for each picture over 60 (`lead_in_checks.apple_limit`), so a long run no longer fails the check for being long (the rate is a guess, not measured on a real 4K run). When a run is longer than the Automatic limits and was asked for, the Run Log (through `preference_note`, not the player's message, which the Swift copy must match) says that encoding takes a while and that a check that still runs out of time gives way only after the encoding. The first full run caught the first version, which put the note in the message. A real cap on the check was not built because checking only part of a run would weaken it.
5. **#170 points 7 and 8:** a section's own Start method choice that the menu no longer lists (after its start was edited) shows as Automatic in `startMenu` (the stored choice stays; the worker gives way anyway; type-checked by the trim-player test, the app was not clicked). In `build_join`, track pairing, sound conversion, the input checks and the leading-pictures check now sit inside `falling_back`, so a failure there with a re-compressed start makes the join again one step down the chain (test: a pairing failure injected into the first attempt gives a join made again with hidden lead-ins). A failure that is not the start's doing comes up again and is reported after the second attempt, at the cost of the cuts being made twice.
6. **Records (4.9):** D-074 holds the rest of the section 2 table, since D-071, D-072 and D-065 already hold its main rows; D-075 holds the sound and setup-data rules of the run plan's section 2 points 1 to 3 that D-060, D-064 and D-070 do not. The user guide topic and PROJECT_PLAN entries are in place.

---

## 5. Order of work (each step can ship on its own)

| Step | Content | Kind | Model |
|---|---|---|---|
| 1 | `choose_start_method`, `plan_exact_start` (no behaviour change yet: every method still runs as `'keyframe'`), join-check `starts` (window read, 2), unit tests for the table. **Additions after the check:** the Dolby Vision row (notice F) and the `reordered` row (notice G); messages state the method actually used, which while step 1 stands alone is always the keyframe start. **Built:** the rules and plan (`2581491`, `01296fc`). **Left:** join-check `starts`, the `reordered` forecast and guard as corrected in 4.3.6. | mechanical | Sonnet |
| 2a | **Blocking for lead-ins: fix #45.** Redesigned in **4.10** after the re-check (E14), in two parts. **2a-i** (4.10.1–4.10.4): read priming and end padding correctly, the rule at each join point, one extra packet before an AAC cut, staging and setup data before MKVToolNix appends. With this alone, MKV joins are right, and MP4 and MOV joins export, but with the drift of E14 f. **2a-ii** (4.10.5): setup data removed again at export, true sound durations, one edit per section, text and chapter re-timing (4.5.3, moved here from step 3), checks and level 3. 2a-i and 2a-ii ship together for MP4 and MOV. **2a-ii was built at `99d2a22` and failed for several cases; it is redesigned (corrections 12 to 18, E16) and reworked as package P04b of the run plan.** Without 2a, a join of clips with AAC into MP4 or MOV stops at the export (nothing is published; level 3 does not cover the export), so lead-ins must not ship before it. | **risky** (sound timing) | Sonnet builds, Opus reviews |
| 2b | **The sound-led layout (4.12, E17), package P04c.** Decode-delay rule, section starts from the sound, one sound edit per track, merged video edits, checks 1 to 5, the export's start-offset check limited to video, notices I, J, K and H withdrawn, the guide paragraph. Replaces 4.10.5's sound edits and level 3. Blocking for lead-ins (step 3), which depend on the decode-delay rule. | **risky** (index writing, sound timing) | Sonnet builds, Opus reviews |
| 2 | `mp4_edits.py`: edit-list plan, writer (moov rewrite keeping box order, `_shift_offsets` with co64 widening), movie timescale (with its Apple check, 4.5.2 point 7), verification 4.5.4 points 1–4 (point 3 as redefined); tests on synthetic H.264 + AAC with B-frames, MP4 and MOV, including a rotated file, an HEVC open-GOP B-frame source (untested so far) and a file past 4 GB (synthetic offsets). **Built in `4d56419`**; 2a-ii replaces its sound edit computation (4.5.2 point 5) and makes it apply to every MP4 and MOV join. | **risky** (box writing) | Sonnet builds, Opus reviews |
| 3 | Checks 5–6 (4.5.4); turn lead-ins on for MP4 and MOV (after 2a); the lead-in part of level 3 (4.4); trim player and join-check texts; USER_GUIDE topic. Text and chapter re-timing (4.5.3) moved to 2a-ii. | **risky** for the switch-on; mechanical for UI and text | Sonnet builds, Opus reviews |
| 4 | `encode_lossless_run`, `reference_hashes` and the lossless proof; HEVC 8-bit only; no metadata copy yet: a source whose pictures in the run carry SEI (other than the skipped types) or RPU units falls back to the keyframe start with notice E, until step 7 | moderate | Sonnet |
| 5 | Section assembly (4.3.4), setup data and its verification (4.3.5, merged here from the former step 6: re-compression must not ship without it), MKVToolNix timing measure and correction (4.3.4 step 4, 4.3.6), the FFmpeg-path guard, section verification (4.3.7), levels 1 and 2 of the fallback (4.4, including the `build_join` restructuring); turn re-compression on for MKV with HEVC 8 and 10-bit. Tests include a source whose keyframes have no setup data (`filter_units=remove_types=32|33|34`) and an injected append failure that must end in attempt 2. | **risky** | Sonnet builds, Opus reviews |
| 5b | **Re-compression in MP4 and MOV (4.11, D-050, E15):** the method chain for MP4 and MOV (re-compression, then lead-in, then keyframe start), the limits, the export without setup-data removal and with completeness cleared, run-time checks 1 to 3 of 4.11 (the Apple check helper bundled in the app), and the settings and per-section override (worker side; the Swift side is in step 3's UI work or a package of its own). | **risky** | Sonnet builds, Opus reviews |
| 6 | (merged into step 5) | — | — |
| 7 | Per-picture metadata copy (4.3.3) for HDR10+ and other SEI, with fixtures (recipe in 9.6); the enhancement-layer refusal. Dolby Vision RPU copying is built and tested here but stays switched off by notice F until #74 is fixed; then remove the Dolby Vision row from `choose_start_method` and run the Dolby Vision fixture end to end. | moderate | Sonnet |
| 8 | Space estimate, progress, stop test; PROJECT_PLAN, decision record and issue comment | mechanical | Haiku or Sonnet |
| 9 | Manual acceptance on a real 4K excerpt: QuickTime Player window, IINA, VLC, and (if available) Infuse or a TV; plus `tools/applesync.swift` (copy `exact/applesync.swift`) | manual | owner or Opus |

**Tests** (in `tests/test_joining.py`; fixtures built with `ffmpeg -f lavfi testsrc2` at 320×180, 25 fps, 12 s, with a 1 kHz click at every whole second and a white box on every 25th picture; skipped if `libx265` or `mkvmerge` is missing):

1. The method table: all rows of section 2.
2. Lead-in, MP4 and MOV: H.264 with B-frames + AAC, 3 sections. Packets unchanged; edits equal the plan; FFmpeg picture sequence around the seams; discarded packets; chapters and subtitles re-timed; `tkhd` matrix unchanged on a rotated and mirrored copy.
3. Re-compression, MKV: HEVC open GOP with B-frames + AAC, 3 sections. Every picture identical; seeks at the 13 positions used in E4; timing correction applied; setup data equals the source's.
4. Re-compression with a source lacking in-band setup data (4.3.5).
5. 10-bit HDR10 + Dolby Vision 8.1 + HDR10+: per-picture bytes equal (checked independently with `dovi_tool extract-rpu` and `hdr10plus_tool extract`).
6. Fallbacks: H.264 into MKV; a monkeypatched encoder that changes one pixel (it must fall back, and the output must have the keyframe start); missing `libx265`; type-63 units present.
7. Stop during encoding.

---

**Changed after the review of P08 (#152, 1 December 2026):** a section after the first with PCM sound gets notice L; a join made again says that it failed as a whole instead of notice E's wording for each clip; the lead-in text says it was exact in tests with Apple's video reader and with FFmpeg.

## 6. Limits that remain

- **Using the joined file again** (#151, D-067, D-068): until P13a to P13c, a join with hidden lead-ins cannot be joined again or remuxed to MKV or WebM. The app refuses with the reason and says so when the join finishes. It remuxes to MP4 and MOV with the pictures still hidden ([hidden-pictures](hidden-pictures.md)). The same holds for a join that lines a sound track up with edit lists (notice J; #160, D-070).
- **FFmpeg-based players and lead-ins:** withdrawn (E17 c). With the decode-delay rule of 4.12, FFmpeg shows lead-in joins exactly, B-frames included. The earlier lateness came from unequal decode delays, not from edit lists as such.
- **H.264 with B-frames and a lead-in:** AVFoundation's reader stalled in 12 of 99 decodes (E17 h). Automatic uses a keyframe start (notice K) until a person has played such joins in QuickTime Player.
- **VLC 3**: about one extra picture at each lead-in seam in software, and a brief flash of hidden pictures with hardware decoding.
- MKV lossless runs are very high bit rate (about 360 Mbit/s at 2792×2160) and are marked level 8.5. Players on this Mac handled them; TVs and streaming boxes were not tested. The owner chose automatic exact starts anyway (D-047), and the help says MP4 or MOV is the safer choice for TVs.
- **Dolby Vision** starts at the keyframe until #74 is fixed (notice F).
- **Re-compression in MP4 and MOV** (4.11) was measured only on a small 8-bit synthetic clip (E15). 10-bit, HDR, 4K and long runs in this layout are tests in step 5b. The `hvc1` label with setup data changing inside the video departs from the letter of ISO/IEC 14496-15, for Apple compatibility, as the app already does since build 61.
- **Lead-ins from MP4 or MOV sources with AAC** wait for #45 (step 2a).
- **Sound at join points in MP4 and MOV, since 4.12 (E17 d):** in step in AVFoundation, FFmpeg by timestamps and FFmpeg as one run, for AAC, AC-3, E-AC-3, PCM and MP3; the last picture before each join is held for 0 to 76 ms (measured), at most `HOLD_LIMIT` (0.1 s). A second sound track that runs longer than the first gets 4.10.5's aligned edits and notice J. Sound codecs not measured (ALAC, FLAC, Opus, Vorbis, TrueHD) stop the join with notice I when there are two or more sections. AVFoundation lists no MP3 track in FFmpeg-written MP4 files, so MP3 was measured in FFmpeg only. **Superseded record:** with the aligned edits of 4.10.5, Apple's frameworks and FFmpeg reading by timestamps keep AAC sound in step to within 0.05 ms. Something that plays FFmpeg's decoded sound as one continuous run hears each section's last packet whole, so it runs later by up to one sound frame per join point (measured 5.3 to 18.1 ms per join), about as much as without edits. That cannot be fixed without re-encoding sound; notice J says so, and MKV is the choice. Which model IINA, mpv and Plex follow could not be measured here (it needs playing sound). VLC 3 reads MP4 with its own code and was not measured.
- **Between trimmed sections** (4.10.5, superseded by 4.12) the next section's sound started up to one sound frame before its first picture. Under 4.12 that sound plays while the earlier picture is held, so it is in step.
- **A clip whose sound stops before its pictures do** (after the hold) stops the join with notice I under 4.12; MKV is suggested. **Earlier record:** a clip whose sound stops or starts more than about a sound frame (plus its own end padding) away from its pictures cannot be lined up in MP4 or MOV without an empty edit inside the track, which FFmpeg 9.0.2 plays as the opening of the file (E16 c). Such a join is published without edits only when the plain export's drift is under half a picture; otherwise it stops and suggests MKV (notice I). Filling longer gaps without an empty edit is an issue (P04b).
- **Sound other than AAC** (superseded by 4.12): AC-3, E-AC-3, PCM and MP3 are in step under 4.12 (E17 d). AVFoundation reads AC-3 256 samples earlier than FFmpeg in the sources too (D-055); it is a property of the decoder, not of the join, and 4.12 needs no rule for it.
- **MKV join points** (E14 b): each later section's pictures start one sound frame (21–23 ms for AAC) after the previous section ends, and the decoder's start-up sound plays in that time. This is how MKVToolNix appends and is unchanged; sound stays in step.
- **Not yet tested:** an HEVC open-GOP B-frame source with a lead-in in MP4 (E6 used H.264); QuickTime Player's own window with the changed movie timescale (AVFoundation's reader accepted it, E14 g); sound codecs other than AAC with edits (not used, see above); the leading empty edit and the switch after a picture of 4.10.5 (steps 3 and section 0; no fixture needed them); Opus cuts (4.10.3).
- Sound in MKV starts on whole sound packets, as today: up to about 21 ms (AAC) or 32 ms (AC-3) of the first packet is lost at an exact start.
- Untested inputs, listed under section 1, fall back or are only covered by the run-time checks.

---

## 7. Owner's answer (D-047)

The question was whether MKV exact starts (lossless re-compression of the frames before the next keyframe) should be on by default, off behind a setting, or asked at each join. The owner answered: **decided automatically for each cut.** A cut on a keyframe is copied without re-compression; otherwise an MKV output uses lossless re-compression at that point. There is no setting and no question per join. The help still says MP4 or MOV is the safer choice for playback on TVs. No question remains open in this design.

---

## 8. Owner decisions this design applies (not reopened)

Both methods are supported; the app chooses for each cut; no method is used when the cut is already on a keyframe; the choice is the best supported for the output and common players; nothing else is re-encoded; no data is lost; everything is documented. Video orientation is kept and checked for both methods in MKV, MP4 and MOV (E9, and 4.3.4 step 7, 4.5.4 point 4).

---

## 9. Proven commands (copied from the experiments)

### 9.1 Lossless run (libx265; tested lossless at 2792×2160 8-bit and 1280×720 10-bit)

```
ffmpeg -v error -y -noautorotate -i SRC -map 0:v:0 -vf "select=between(n\,87\,99)" -fps_mode passthrough \
  -c:v libx265 -pix_fmt yuv420p10le \
  -x265-params "lossless=1:keyint=100000:min-keyint=100000:scenecut=0:open-gop=0:bframes=0:wpp=0:info=0:repeat-headers=1:qpfile=f.qp:log-level=error" \
  -f hevc run.hevc
```

`f.qp` holds `0 I` then `1 P` … ; the `select` on `n` is for tests only. The product uses the time-based `select` with `-copyts` (4.3.1).

### 9.2 Lossless check

`ffmpeg -i run.hevc -pix_fmt <fmt> -f framemd5 -` must equal the source's `framemd5` for the same pictures.

### 9.3 Section assembly (tested in E4, E8, E9)

```
ffmpeg -v error -i SRC -map 0:v -c copy -frames:v 0 head.mkv
mkvmerge -q -o run.mkv --timestamps 0:run.txt run.hevc
ffmpeg -v error -copyts -ss <K> -i SRC -map 0:v:0 -c copy -avoid_negative_ts disabled \
  -bsf:v "noise=drop=lt(pts*tb\,<K>-0.0005),setts=pts=PTS-<K>/TB:dts=DTS-<K>/TB[,hevc_mp4toannexb]" tail.mkv
mkvmerge -q -o video.mkv head.mkv + run.mkv + --sync 0:-40 tail.mkv   # -40 measured, never assumed
mkvmerge -q -o section.mkv video.mkv others.mka
```

The product drops packets by number (`packet_drop_expression`), as today, not by `pts` as in this test version.

### 9.4 Final join timing correction (tested on 3 sections)

`mkvmerge -q -o j.mkv c1.mkv + --sync 0:-40 c2.mkv + --sync 0:-73 c3.mkv`, with values measured in one uncorrected pass.

### 9.5 Orientation restore

```
mkvpropedit section.mkv --edit track:v1 --set projection-pose-yaw=180 --set projection-pose-roll=-90
```

The values come from the source's `mkvmerge -J` properties.

### 9.6 HDR fixtures

```
x265 -D 10 --colorprim bt2020 --transfer smpte2084 --colormatrix bt2020nc --master-display ... --max-cll 1000,400 --hdr10
dovi_tool generate -j gen.json -o rpu.bin
dovi_tool editor -i rpu.bin -j ed.json -o rpu2.bin
```

- `gen.json` has profile 8.1 and length 300.
- `ed.json` gives every frame a different active-area bottom offset, which makes each RPU unique.
- Then run `dovi_tool inject-rpu`, and `hdr10plus_tool inject -j p.json`, where `p.json` gives one scene per frame with `AverageRGB = 1000 + frame`.

Both tools keep **display order**; this was checked by matching bytes against each packet's time.

### 9.7 Edit lists, sample descriptions and Apple checks

- **Edit lists:** `exact/editlist.py` (`START@DURATION` ranges on the current timeline; folds in the existing single edit; leaves `tkhd` matrices alone).
- **Sample descriptions** (kept for reference; not used by the product): `exact/stsd2.py` with `CLONE=1`.
- **Apple check:** `exact/applesync.swift`, compiled with `swiftc -parse-as-library -O`. It reports pictures identical, timing irregularities, clicks against flashes, and seek results. Set `TENBIT=1` for 10-bit.

### 9.8 Step 2a measurements (E14)

The scripts were in the scratch folder `plan45/`: `drive.py` runs the real `run_join_job` with the candidate changes patched in, `compare.py` measures with FFmpeg, `applecmp.py` with AVFoundation, and `seamedits2.py` writes the edits. The parts that matter:

- **Priming as FFprobe prints it:** `ffprobe -select_streams a -show_packets -show_entries 'packet=pts_time:packet_side_data=skip_samples,discard_padding' -of compact=p=0 F` gives `side_datum/skip_samples:skip_samples=1024|side_datum/skip_samples:discard_padding=0`.
- **Setup data in keyframes:** count the lines of `ffmpeg -i F -map 0:v:0 -c copy -bsf:v "noise=drop=not(key)" -f framehash -` against the same with `,filter_units=pass_types=33` added (E13c).
- **Remove it at export:** `ffmpeg -i joined.mp4 -map 0 -c copy -bsf:v "filter_units=remove_types=32|33|34" -tag:v hvc1 out.mp4`.
- **Sound placed by timestamps** (as players that follow them do): decode with `-af aresample=async=1:min_hard_comp=0.0005:first_pts=0`.
- **Edits that fixed the drift** (four 4 s H.264 + AAC 48 kHz sections, video timescale 16000): every sound `stts` entry set to 1024. Video edits `(64000, first picture media time)` for each section. Sound edits `(64000, 1024)`, `(64000, 194560)`, `(64000, 388096)`, `(64000, 581632)`, that is, `189 × 1024 × k + 1024`. The written moov came from `mp4_edits.apply_edits` and `mp4_edits.new_index`, with a hand-made plan.
- **AVFoundation dump**, compiled with `swiftc -parse-as-library -O appledump.swift -o appledump`. Use it as `appledump FILE PREFIX`. It writes `PREFIX.frames` (time and MD5 of every decoded picture) and `PREFIX.pcm` (mono 16-bit at the track's own rate):

```swift
import AVFoundation
import CryptoKit
func md5(_ image: CVPixelBuffer) -> String {
    CVPixelBufferLockBaseAddress(image, .readOnly); defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    var hash = Insecure.MD5()
    for plane in 0..<CVPixelBufferGetPlaneCount(image) {
        let base = CVPixelBufferGetBaseAddressOfPlane(image, plane)!, stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane)
        let bytes = CVPixelBufferGetWidthOfPlane(image, plane) * (plane == 0 ? 1 : 2)
        for row in 0..<CVPixelBufferGetHeightOfPlane(image, plane) { hash.update(bufferPointer: UnsafeRawBufferPointer(start: base + row * stride, count: bytes)) }
    }
    return hash.finalize().map { String(format: "%02x", $0) }.joined()
}
@main struct Dump { static func main() async {
    let args = CommandLine.arguments, asset = AVURLAsset(url: URL(fileURLWithPath: args[1]))
    if let track = try? await asset.loadTracks(withMediaType: .video).first, let reader = try? AVAssetReader(asset: asset) {
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])
        reader.add(output); var lines = ""
        if reader.startReading() { while let s = output.copyNextSampleBuffer() { if let i = CMSampleBufferGetImageBuffer(s) { lines += String(format: "%.6f ", CMSampleBufferGetPresentationTimeStamp(s).seconds) + md5(i) + "\n" } } }
        try? lines.write(toFile: args[2] + ".frames", atomically: true, encoding: .utf8)
        print("video", reader.status == .completed ? "completed" : "failed")
    }
    if let track = try? await asset.loadTracks(withMediaType: .audio).first, let reader = try? AVAssetReader(asset: asset) {
        let rate = (try? await track.load(.formatDescriptions))?.first.flatMap { CMAudioFormatDescriptionGetStreamBasicDescription($0)?.pointee.mSampleRate } ?? 48000
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false, AVNumberOfChannelsKey: 1, AVSampleRateKey: rate])
        reader.add(output); reader.startReading(); var data = Data()
        while let s = output.copyNextSampleBuffer() { if let b = CMSampleBufferGetDataBuffer(s) {
            var bytes = [UInt8](repeating: 0, count: CMBlockBufferGetDataLength(b)); CMBlockBufferCopyDataBytes(b, atOffset: 0, dataLength: bytes.count, destination: &bytes); data.append(contentsOf: bytes) } }
        try? data.write(to: URL(fileURLWithPath: args[2] + ".pcm")); print("audio rate", Int(rate), "samples", data.count / 2)
    }
}}
```

The sound lag of a section is found by taking 1024 samples of the source's decode at 0.5, 2.0 and 3.5 s after its first picture, and searching ±3000 samples around the expected position in the output's decode for the smallest difference. A lag of 0 with a difference of 0 means sample-exact.

### 9.9 Re-compression in MP4 and MOV (E15)

```
ffmpeg -noautorotate -i hevc-1.mp4 -map 0:v:0 -vf "select=between(n\,10\,23)" -fps_mode passthrough -c:v libx265 -pix_fmt yuv420p \
  -x265-params "lossless=1:keyint=100000:min-keyint=100000:scenecut=0:open-gop=0:bframes=0:wpp=0:info=0:repeat-headers=1:log-level=error" -f hevc run.hevc
ffmpeg -i hevc-1.mp4 -map 0:v -c copy -frames:v 0 head.mkv
mkvmerge -q -o run.mkv --timestamps 0:run.txt run.hevc                       # run.txt: v2, 41.708333 ms steps
ffmpeg -copyts -ss 1.001 -i hevc-1.mp4 -map 0:v:0 -c copy -avoid_negative_ts disabled \
  -bsf:v "noise=drop=lt(pts*tb\,1.001-0.0005),setts=pts=PTS-1.001/TB:dts=DTS-1.001/TB,hevc_mp4toannexb" tail.mkv
mkvmerge -q -o video.mkv head.mkv + run.mkv + tail.mkv                       # first tail keyframe at 0.584 s: no correction needed here
ffmpeg -i hevc-2.mp4 -map 0:v:0 -c copy -bsf:v hevc_mp4toannexb a.mkv
mkvmerge -q -o j.mkv a.mkv + video.mkv
ffmpeg -i j.mkv -map 0 -c copy -tag:v hvc1 j.mp4                             # one sample description, hvcC from the source
ffmpeg -hwaccel videotoolbox -hwaccel_output_format videotoolbox_vld -i j.mp4 -map 0:v:0 -vf hwdownload,format=nv12 -pix_fmt yuv420p -f framemd5 -
```

VLC was run headless with no sound and every shown picture saved (the earlier `exact/vlcwatch.py`):

```
VLC -I dummy --no-audio --vout=vdummy --codec=avcodec --video-filter=scene --scene-format=png --scene-ratio=1 --scene-path=DIR FILE vlc://quit
```

The captured pictures were matched in order against VLC's own capture of the sources. Exact seeks in AVFoundation used `AVAssetImageGenerator` with zero tolerance, comparing each picture with the one at the same position in the source.

### 9.10 Sound at join points after P04 (E16)

The scripts were in the scratch folder `p04-design/`: `capture.py` runs the real `run_join_job` (at `99d2a22`, with the staging of 4.10.3 patched in for the "wide" runs) and keeps the unedited export and the section facts; `measure.py` writes edits with a candidate planner and measures; `drift.py` reads the plain export's drift from its tables. The parts that matter:

- **The planner as tested** (the `align` planner; 4.10.5 adds the candidate loop with the coverage test, the one-frame limit for cut sections, the switch after a picture, and the plain-words errors). `before` is `M_k`, `p` is `p_k`, `starts[k]` is `T_k` in movie ticks:

```python
for k, section in enumerate(sections):
    sound = section['sound'][number]
    frames = sum(count * each for count, each in sound['runs'])
    p = before - sound['lead'] * rate
    if k == 0:
        m, s = round(p), Fraction(0)
    else:
        lowest = before + frame if cut else before
        m = before + frame * ((p - before + Fraction(rate, 1000)) // frame)
        if m < lowest:
            m += frame
        s = Fraction(starts[k], scale) - (p - m) / rate
    switches.append((s, m, before, frames))
    before += frames
ticks = [round(s * scale) for s, *_ in switches] + [total]
edits = [(ticks[k + 1] - ticks[k], m) for k, (s, m, lo, frames) in enumerate(switches)]
# then: every edit's media end, m + duration * rate / scale, must be <= lo + frames
```

- **Drift of a plain export from its tables:** for section k, `p_k / rate − sound_offset − (min display time of the section's pictures / video_scale − video_offset)`, where each offset is `mp4_edits._offset(track, movie_scale, media_scale)` and `p_k` counts sound as `packets × frame` per section.
- **What FFmpeg plays:** `ffprobe -show_packets -show_data_hash sha256 -show_entries packet=stream_index,pts,duration,flags,data_hash` with and without `-ignore_editlist 1`; packets without `D` in `flags` are played. An empty edit inside a track showed up as the track's first packets again, not discarded.
- **Sound placed as one run:** `ffmpeg -i F -map 0:a:0 -ac 1 -f s16le -` (no `aresample`). By time and Apple as in 9.8.
- **SEI in packets:** `ffmpeg -i F -map 0:v:0 -c copy -bsf:v filter_units=pass_types=39 -f framehash -` lists only packets that still hold something; none for x265 clips made by `media_fixtures`.
- **Apple-encoded AAC fixture:** as `media_fixtures.make_clip`, with `-c:a aac_at -b:a 128k` (start skip 2112).

### 9.11 Layouts and decode delay (E17)

Scratch folder `layout/` beside this file (it can be cleared): `scripts/gen.py` (clips with the burst signal: `aevalsrc='(0.3+0.1*mod(floor((t+0.243)/0.25),6))*sin(2*PI*4000*t)*lt(mod(t+0.243,0.25),0.001)'`), `scripts/mp4lab.py` (sample-level writer; `build2` and `build3` are the layouts, `video_layout` and `constant_delay` the decode-delay rule), `scripts/measure.py` (the three readings), `scripts/fixapp.py` (the rebuild applied to an app-made join), `scripts/stress.sh` (repeated AVFoundation decodes with a time limit).

- FFmpeg's picture times, both kinds: `ffprobe -select_streams v:0 -show_entries frame=pts_time,best_effort_timestamp_time -of csv=p=0 FILE`, paired with `ffmpeg -i FILE -map 0:v:0 -fps_mode passthrough -f framemd5 -` for identities.
- FFmpeg sound as one run: `ffmpeg -i FILE -map 0:a:0 -ac 1 -f s16le -` (no `aresample`), placed from the stream's `start_time`.
- The prediction of E17 a: for each video edit `(duration, m)`, `d` = the decode time of the first sample in decode order with `dts + ctts >= m`; lateness of edit k = `((m_k − d_k) − (m_0 − d_0)) / timescale`.

**Terminal line (2 December 2026):** built in `be1a06a`, `f8655ca`, `99d2a22`, `10aa85c`, `897874c`, `7ee8e85`, `6662e3d`, `35223f9`, `f6f8deb`, `34e298b`, `7d0b167`, `0532a48`, `c057fdd`, `226107e`, `15990e2`, `ccec1d6`, `c0ccae3`, `7e5a2a7`, `1378a8a`, `86646d9` (packages P02 to P13, with the decisions D-038 to D-077; not yet independently reviewed as a whole). What is not built is tracked in issues #45, #65, #135, #137, #139, #146, #147, #148, #149, #174 and #189; this document is history and is no longer kept up to date.
