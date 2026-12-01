# Exact starts in Joining: design

Status, 1 December 2026: design for #65 (D-038, D-040). Awaiting an independent check; not built. Experiment scripts it mentions were temporary.

Issue #65 · decisions D-002 (in part), D-036, D-038, D-040, D-042, D-043, D-044, D-046 · written 1 December 2026 for a builder on a cheaper model. Not yet reviewed.

**The feature.** A trimmed section in Joining starts on exactly the frame the user chose. Nothing loses quality, and nothing except the pictures before the next keyframe is ever re-encoded.

**The result in one paragraph.** Every cut that starts on a keyframe is copied, as it is today. When the output is **MP4 or MOV**, a start that is not on a keyframe uses a **hidden lead-in**. The section is still copied from the keyframe before the chosen frame, and edit lists on the video and sound tracks tell players to skip the pictures before the chosen frame. When the output is **MKV** and the video is **HEVC**, the app uses **lossless re-compression**: the pictures from the chosen frame up to the next keyframe are encoded again with x265 in lossless mode, and their HDR10+, Dolby Vision and other per-picture data is copied over byte for byte. Every other case starts at the keyframe before the chosen frame, as today, and the user is told why and what to choose instead. If any check fails while the job runs, that clip falls back to the keyframe start, is checked again, and the user is told. A wrong file is never published.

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
| MP4, MOV | H.264 or HEVC, any profile, bit depth, HDR or Dolby Vision; chosen frame not a keyframe | **Hidden lead-in**. The section is copied from the keyframe before the chosen frame, as today. Video and sound get edit lists; subtitles and chapters are re-timed. | E6, E7, E9. It is the only method that is right in Apple, FFmpeg and mpv and close to right in VLC. Re-compression loses whole runs in VLC (E1, E5). Packets are never changed, so D-044 is met. |
| MP4, MOV | Any other codec | **Keyframe start**, with notice A | Not tested |
| MKV | HEVC, 8 or 10-bit 4:2:0, progressive, single-layer (SDR, HDR10, HLG, HDR10+, Dolby Vision 5 or 8.x); chosen frame not a keyframe; the section reaches the next keyframe | **Lossless re-compression** of the pictures from the chosen frame up to, but not including, the next keyframe | E4, E8, E9. An MKV cannot hold a hidden lead-in. |
| MKV | HEVC with a Dolby Vision enhancement layer (NAL type 63 anywhere in the group of pictures), 12-bit, 4:2:2, 4:4:4 or interlaced; or the section ends before the next keyframe | **Keyframe start**, with notice B | Untested, or would break the enhancement layer (4.3.3) |
| MKV | H.264 | **Keyframe start**, with notice C | E10 |
| MKV | Any other codec | **Keyframe start**, with notice A | Not tested |
| any | Tools missing: FFmpeg without the `libx265` encoder, or MKVToolNix missing (MKV re-compression only) | **Keyframe start**, with notice D | — |
| any | A check fails while the job runs (section 5) | That clip is rebuilt with a **keyframe start** and checked again, with notice E | Owner: never publish a wrong file |

**Notices.** These go to the trim player, the join check and the run log, in plain words.

- **A:** "Frame N is not a keyframe. Exact starts are available for H.264 and HEVC video, so this section starts M frame(s) early, at keyframe K."
- **B:** "Frame N is not a keyframe, and this video (reason) cannot be started exactly in MKV yet. It starts M frame(s) early. Choose MP4 or MOV for an exact start." The reasons are: "has a Dolby Vision enhancement layer", "is 12-bit", "uses 4:2:2 or 4:4:4 colour", "is interlaced", "ends before its next keyframe".
- **C:** "Frame N is not a keyframe. An exact H.264 start in MKV would need a kind of H.264 that common players decode wrongly. This section starts M frame(s) early. Choose MP4 or MOV for an exact start."
- **D:** "An exact start in MKV needs FFmpeg with the x265 encoder and MKVToolNix. Use Set Up Tools, or choose MP4 or MOV."
- **E:** "Clip 2 (name): the exact start could not be checked (reason), so it starts M frame(s) early, at keyframe K. The rest of the join was checked as usual."

**What the user is shown.**

- **Trim player, before joining.** The existing `cutSummary` line, "A section can only start on a keyframe…", is replaced by one of these:
  - Copy: "Exactly the frames you chose, without re-encoding." (unchanged)
  - Lead-in: "Frame N is not a keyframe. The join keeps the M frame(s) before it hidden, so players start exactly at frame N. Nothing is re-encoded. VLC may show a frame or two of the hidden part at the join."
  - Re-compression: "Frame N is not a keyframe. The join re-compresses frames N to P (M frames) without any loss of quality and copies the rest. That adds about X MB and a short encoding step."
  - Fallback: notice A, B, C or D, followed by the existing "Start at Frame K Instead" button.
- **Join check, before joining.** The `MEEDYA_JOIN_CHECK` result gains `starts`: a list with one entry for each clip that has a start, of the form `{clip, frame, method, frames, extraBytes, message}`. The Joining tab shows `message` under the clip's row. No approval is needed: these are not losses.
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

1. **MP4 and MOV use hidden lead-ins, not re-compression.** D-038 asks for the method best supported by common players. A lead-in is never more than a picture or two out in any player tested. Re-compression loses whole runs in VLC (E1, E5, E6). A lead-in also needs no encoder, leaves every packet untouched, and is already being supported across the suite (D-042).
2. **H.264 in MKV starts at the keyframe and suggests MP4 or MOV** (E10: common players decode it wrongly, and D-038 rules that out).
3. **When something fails at run time, the app falls back to the keyframe start and says so** (owner instruction for this task).
4. **In an MKV join that has a re-compressed start, every keyframe carries its setup data (VPS, SPS, PPS) inside the video** when the source does not already. This is a packaging change: picture data is untouched, nothing is lost (D-044 holds), and it is reported in the log. Without it, MKVToolNix writes the lossless run's setup data into later keyframes and corrupts them (4.3.5).
5. **Pictures re-compressed losslessly carry every per-picture item of the source** (D-044, D-046), except the SEI messages that only describe the old compressed data: buffering period (0), picture timing (1), recovery point (6), active parameter sets (129), decoding unit info (130), decoded picture hash (132) and scalable nesting (133). These are listed in the log.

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

- `-noautorotate` is mandatory (E9).
- Do not pass HDR options. FFmpeg passes the colour signalling over by itself (tested: identical `color_*`, sample aspect ratio and chroma location). Mastering-display and light-level SEIs come from the source in 4.3.3.
- Then check, with FFmpeg, that the profile equals the source's (`Main` or `Main 10`) and that `color_range`, `color_space`, `color_transfer`, `color_primaries`, `sample_aspect_ratio`, `chroma_location`, `pix_fmt`, width and height all equal the source's. Any difference means fallback.
- **Speed and stopping.** The encode is one FFmpeg process in the worker's process group, so Stop ends it (job_control) and the staging folder is removed. Report progress with `-progress pipe:1`, or by the size of `run.hevc`, as a fraction of `n`.

#### 4.3.2 `reference_hashes(source, video, plan)`

Run the same FFmpeg decode without the encoder: `… -vf select=… -pix_fmt <pix_fmt> -f framemd5 -`. This gives the `n` reference hashes **and** their times (with `-copyts` the time column is the source's own time). Check that there are `n` of them and that the times equal `plan['recompress']`. Do the same for `run.hevc` (`ffmpeg -i run.hevc -pix_fmt <pix_fmt> -f framemd5 -`). The hash lists must be equal. This is the lossless proof.

#### 4.3.3 `copy_picture_metadata(source, video, plan, run_path)` rewrites `run.hevc` in place

1. Read the source packets from the keyframe before the chosen frame up to `next_key`:

   ```
   ffprobe -v error -select_streams <v> -read_intervals <first_key_time - ε>%<key_time + ε> -show_packets -show_data -show_entries packet=pts_time,flags,data -of json SRC
   ```

   Split each packet into NAL units. Use 4-byte length prefixes; read the size from `hvcC` byte 21 (`lengthSizeMinusOne`). Fall back to start codes if the payload starts with `00 00 01` or `00 00 00 01`, which is the case for TS inputs (D-045). Remove emulation prevention only to read SEI headers. Copied units stay byte for byte.
2. If any NAL in that range has type 63 (a Dolby Vision enhancement layer), stop and fall back (notice B).
3. **Per picture:** for each picture `p` in `recompress`, take the source packet with that display time and keep these units in order:
   - prefix SEI (type 39) and suffix SEI (type 40) units, rebuilt to hold only messages whose `payloadType` is not in `EXACT_START_SKIPPED_SEI` (if nothing is left, drop the unit);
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
   ffmpeg -nostdin -v error -i SRC -map 0:<v> -c copy -frames:v 0 -map_chapters -1 head.mkv
   ```

   FFmpeg's own reader complains about this file; MKVToolNix reads it correctly (tested). Check with `mkvmerge -J head.mkv`: one video track and no frames.
2. `run.txt` is a timestamp file in format v2: the header `# timestamp format v2`, then one line per picture, `(pts - S) * 1000` with 6 decimals. Then:

   ```
   mkvmerge -q -o run.mkv --timestamps 0:run.txt run.hevc
   ```

3. `tail.mkv` is today's `trim_join_clip` FFmpeg command restricted to the video track. It uses the packet list `plan['kept'][video]` (from `next_key`, with the pictures shown before it dropped), with `setts` subtracting the key time, and, **only when 4.3.5 requires it**, `,hevc_mp4toannexb` appended to the video `-bsf` chain.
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

Rule: `join_needs_inband_setup(sources, movies, starts)` reads the first keyframe packet of each clip, and the keyframe at `next_key`, with `ffprobe -read_intervals T%+#1 -show_data`. If **any** clip in a join that has a re-compressed start has a keyframe without in-band VPS, SPS and PPS, then **every** clip's video is staged through `hevc_mp4toannexb`:

- trimmed clips: append the filter to their existing `-bsf` chain;
- untrimmed clips: stage them with `ffmpeg -i SRC -map 0 -c copy -bsf:v hevc_mp4toannexb cut-i/whole.mkv` (an extra copy; counted in 4.7).

Log: "Clip N: its keyframes now carry their setup data inside the video, as many files already do. Picture data is unchanged."

#### 4.3.6 Timing correction in the final MKVToolNix append

When sections that start with a lossless run are appended, MKVToolNix shifts their video against their sound (measured: 40 ms and 73 ms on the second and third sections). Change `append_join_clips(..., video_sync=None)` so that it accepts a list of milliseconds, one per source, and puts `--sync <video track id>:<ms>` in front of that source. Then, in `run_join_job`:

1. Append without corrections.
2. Call a new `measure_join_offsets(staged, output, movies, scratch)`. It is `verify_join_packets`' comparison, but instead of raising it returns, for each section, `video_delta - audio_delta` in ms. Use the median per track over the section.
3. If every value is 0 (±2 ms), go on to `verify_join_output` as today.
4. Otherwise run the append **once** more with `video_sync = [-value for each section]`. Apply the values measured in the uncorrected pass all at once: measuring again after a partial correction gives wrong values (tested). Then call `verify_join_output`.
5. If that fails, use today's FFmpeg path, then fallback. Note that the FFmpeg concat path cannot handle B-frame MKV parts, so for joins with re-compressed starts, skip it and go straight to fallback E for the re-compressed clips.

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

Wrap the per-clip work in `run_join_job`:

```python
try:
    staged[i], movies[i] = trim_join_clip(..., method=choice['method'])
except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
    if choice['method'] in ('recompress', 'lead-in'):
        notices_e.append(...)
        progress(...)
        staged[i], movies[i] = trim_join_clip(..., method='keyframe')   # today's path
    else:
        raise
```

`job_control.Cancelled` is a `BaseException`, so it is not caught here (stop still works). For a lead-in failure after export (4.5.4), drop the edits for every section and publish the verified keyframe-start MP4. Log that, add notice E for each affected clip, and keep going.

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
5. Map the visible start to presentation time with the track's existing single edit (fold in its offset, as `editlist.py old_offset` does). For the sound track, `media_time = round(t_visible_start × audio_timescale + audio_offset)` and `duration` is the same as the video's. Round to the nearest tick and log the largest rounding: it is at most half a sample.
6. Every section gets an edit, including those without a lead-in, so that the gaps left by the existing join are closed. This was tested.
7. **Movie timescale.** Set `mvhd.timescale` to the video media timescale, so that video edit durations are exact. Rescale `mvhd.duration`, every `tkhd.duration` and every other track's existing `elst` durations to match.

Refuse (then fall back) if a track has an edit list other than one entry, or one empty entry plus one entry; if there are several video tracks; or if any audio or video `media_time` comes out negative.

#### 4.5.3 `retime_text_tracks(moov, visible_map)`

`visible_map(t)` takes an old presentation time to a new one. Times inside a hidden range map to the end of that range.

- **Subtitle tracks** (`tx3g`, `text` handlers other than the chapter track): rebuild `stts` from each sample's mapped start time. A sample that falls wholly inside a hidden range keeps its data but gets duration 0 and is **removed** from the table: rewrite `stsz`, `stsc` (one sample per chunk) and `stco` or `co64` from the kept samples. No sample can cross a cut, because of the subtitle check in 4.2.
- **Chapter track** (the track named in the `tref`/`chap` of the video track): handle it the same way. A chapter that starts inside a hidden range moves to the visible start. If two chapters end up at the same time, keep the later one. Also rewrite `udta/chpl` (Nero, in units of 100 ns) if it is there.
- Do **not** give text tracks edit lists (E7).

#### 4.5.4 Writing the file and `verify_hidden_lead_ins(before, after, plan)`

The export uses `+faststart`, so the moov comes before the media data. Write a new file in the same staging folder: the new moov, then every other top-level box copied in order, with each `stco`/`co64` entry shifted by `len(new_moov) - len(old_moov)`. Change nothing else. Then check:

1. `ffprobe -ignore_editlist 1 -show_packets -show_data_hash sha256` on `before` and on `after`: the lists (stream, size, hash, dts, pts) must be identical.
2. The edits read back equal the plan, as integers.
3. `ffprobe -show_packets` on `after`, **with** edit lists. The packets FFmpeg marks for discarding (`D` flag) must be, in each section, exactly the lead-in pictures. Sound is allowed one packet either side of each seam, because FFmpeg rounds sound to packets.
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
- `'recompress'`: `n × width × height × 1.5 × (2 if pix_fmt is 10-bit else 1) × 0.5 × 3`. The 0.5 is above the measured 0.18–0.23 of raw size; the 3 counts `run.hevc`, `run.mkv` and `video.mkv`/`section.mkv`. Add the size of every untrimmed clip when 4.3.5 applies.

Report it in the join check `starts[].extraBytes`, and use the existing "Not enough free space…" message unchanged.

### 4.8 Stop handling

No new mechanism is needed. FFmpeg, ffprobe and mkvmerge run in the worker's process group. Stop sends them SIGTERM and then SIGKILL, raises `Cancelled`, and `job_control.staging` removes `cut-i/` with `run.hevc` and the rest. The new MP4 written in 4.5.4 is in the staging folder until `publish_file`. Do **not** wrap encoding in `unstoppable()`.

Add one test: Stop during `encode_lossless_run` (a monkeypatched slow command) leaves no files and exits 130.

### 4.9 Documentation (part of each step; D-039 and the workstation rules)

- `docs/USER_GUIDE.md`: a "Starting a section on any frame" topic. It covers the three methods in plain words, what each output does, why MKV H.264 starts at a keyframe, the VLC note, and space and time.
- `docs/PROJECT_PLAN.md`: replace the "exact starts" findings with section 1 here, and correct the VLC record (E12).
- `docs/decisions/`: a new record, "Exact-start method for each output", applied from D-038 and D-040. It holds the table in section 2, and it rules out MP4 re-compression, single-description renumbering and H.264 lossless in MKV. Add it to the README index. The owner's answer to Q1 (section 7) becomes a separate record.
- Issue #65: a comment with the evidence summary and a link to this design's commit.

---

## 5. Order of work (each step can ship on its own)

| Step | Content | Kind | Model |
|---|---|---|---|
| 1 | `choose_start_method`, `plan_exact_start` (no behaviour change yet: every method still runs as `'keyframe'`), join-check `starts`, unit tests for the table | mechanical | Sonnet |
| 2 | `mp4_edits.py`: edit-list plan, writer (moov rewrite with offset shift), movie timescale, verification 4.5.4 points 1–4; tests on synthetic H.264 + AAC with B-frames, MP4 and MOV, including a rotated file | **risky** (box writing) | Sonnet builds, Opus reviews |
| 3 | Text and chapter re-timing (4.5.3) and checks 5–6; turn lead-ins on for MP4 and MOV; fallback (4.4); trim player and join-check texts; USER_GUIDE topic | **risky** for re-timing; mechanical for UI and text | Sonnet |
| 4 | `encode_lossless_run`, `reference_hashes` and the lossless proof; HEVC 8-bit only; no metadata copy yet (fall back if the source has per-picture SEI or RPU) | moderate | Sonnet |
| 5 | Section assembly (4.3.4), MKVToolNix timing measure and correction (4.3.4 step 4, 4.3.6), section verification (4.3.7); turn re-compression on for MKV with HEVC 8 and 10-bit | **risky** | Sonnet builds, Opus reviews |
| 6 | In-band setup-data normalisation (4.3.5), with a test fixture whose keyframes have none (`filter_units=remove_types=32|33|34`) | **risky** | Sonnet |
| 7 | Per-picture metadata copy (4.3.3) with fixtures for HDR10 + Dolby Vision 8.1 + HDR10+ (recipe in 9.6), and the enhancement-layer refusal | moderate | Sonnet |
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

## 6. Limits that remain

- **FFmpeg-based players** (IINA, mpv, and probably Plex and Jellyfin) show lead-in joins of **B-frame** sources one picture late at each seam, with up to about 60 ms sync error in that section. This is FFmpeg's edit-list handling; Apple's is exact.
- **VLC 3**: about one extra picture at each lead-in seam in software, and a brief flash of hidden pictures with hardware decoding.
- MKV lossless runs are very high bit rate (about 360 Mbit/s at 2792×2160) and are marked level 8.5. Players on this Mac handled them; TVs and streaming boxes were not tested (Q1).
- Sound in MKV starts on whole sound packets, as today: up to about 21 ms (AAC) or 32 ms (AC-3) of the first packet is lost at an exact start.
- Untested inputs, listed under section 1, fall back or are only covered by the run-time checks.

---

## 7. Question for the owner

**Q1. MKV files with exact starts on TVs and streaming boxes.**

*Background.* In MKV, an exact start means the app re-compresses the few pictures between the chosen frame and the next keyframe with lossless compression. Lossless pictures are far bigger than normal ones: for a 4K film, about 360 megabits a second for that moment (usually under a second or two), against perhaps 40–80 normally. The video's own label, the "level", which tells a player how demanding the video is, says "no limit" for those pictures, because the encoder refuses to give lossless pictures a lower label. QuickTime is not involved, because it does not play MKV. VLC, IINA and FFmpeg on this Mac played them perfectly. TVs and streaming boxes (Apple TV with Infuse, Plex on a TV, and so on) could not be tested here. Some of them may stutter for that moment, or refuse those pictures.

*Options.*

- **(a) Exact starts in MKV are on by default.** The trim player and the help say: "For playback on TVs, MP4 or MOV is the safer choice for exact starts." Effect: users get exactly what they chose. Someone with a strict TV may see a short glitch at the join.
- **(b) MKV starts at the keyframe by default.** An "Exact start in MKV (re-compresses a few frames losslessly)" setting turns it on. Effect: no risk on TVs. Users who do not find the setting get a section that starts a few frames early, as today.
- **(c)** As (a), but the app writes a gentler "level" label on those pictures than the truth. Effect: strict devices are more likely to try to play them. The label would be false, and some devices could then run out of buffer. Not recommended.

*Recommendation:* **(a)**. It follows D-038 (exact starts, best method for the output), the evidence shows no fault in any player tested, and the advice points TV users to MP4 or MOV, where no re-compression happens at all. Building can go ahead with (a); (b) would be a small later change, a setting plus one condition in `choose_start_method`.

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
