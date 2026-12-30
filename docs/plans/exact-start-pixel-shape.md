# Plan: an exact MKV HEVC start fails with "The re-compressed pictures differ in sample aspect ratio"

**Closed:** built (`067ad55`) and published.

**Status, 4 December 2026:** landed in 067ad55, not yet reviewed. Not yet run: the owner's whole join.

Plan: Opus, 4 December 2026. Built on the branch `fix/join-space-and-output-names` (issue #309). The decision number is D-144, not the proposed 142.

Planner: Opus, 4 December 2026. Analysis only (no repository changes). Code read at build 70 = `2dda274`
(`src/engine/lossless.py` there is identical to `origin/main`). The two source files are called **source file A** (clips 1
and 3) and **source file B** (clip 2) here. They were read with the owner's permission of 4 December 2026, headers and
the few packets around the cut only, with `nice`; nothing was copied out of them except a 2-frame test result that was
written to a scratch folder and deleted at once. All other measurements used generated clips.

## 1. What happened (run log of 4 December 2026, 11:29 to 11:38)

- The join check promised clip 2 an exact start at frame 4109 by re-compressing frames 4109 and 4110 without loss.
- `encode_lossless_run` spent 6 min 54 s (11:31:12 to 11:38:06) and then raised
  `ValueError: The re-compressed pictures differ in sample aspect ratio.` at the `SAME` field loop.
- The section fell back to keyframe 4081, 28 frames early. Nothing was lost, but the start was not exact.

## 2. The cause (reproduced, then confirmed on the real headers)

**What is compared.** `SAME` includes `sample_aspect_ratio`. `old` is the pixel shape that the source's video states
at the keyframe, read by `_own_pixel_shape` (picture_shapes.runs_of on a raw stream: ffprobe's
`sample_aspect_ratio` of that key picture, as a `Fraction`). `new` is ffprobe's `sample_aspect_ratio` of the
re-compressed `run.hevc`. Values `0:1` and `1:1` are treated as "nothing stated".

**How the encoder is told the shape.** `filters += ',setsar=N/D'`. FFmpeg's `setsar` filter has an option `max`
whose **default is 100** (`ffmpeg -h filter=setsar`: "set max value for nominator or denominator in the ratio ...
(default 100)"). Any ratio with a term above 100 is replaced by the nearest fraction with terms up to 100. Measured:
118/81 becomes 67:46, 160/99 becomes 97:60, 5760/4739 becomes 79:65, **34364/34627 becomes 99:100**. x265 then writes
the rounded value, and the check (correctly) refuses it.

**The real headers (read-only, 4 December 2026).** Both files are identical in these fields:

| Field | Source file A | Source file B |
|---|---|---|
| Codec, profile, pixel format | HEVC, Main, yuv420p | same |
| Picture size (coded) | 2792 x 2160 (2800 x 2160) | same |
| Pixel shape stated inside the video (SPS VUI) | `aspect_ratio_info_present_flag=1`, `aspect_ratio_idc=255` (a pair follows), `sar_width=34364`, `sar_height=34627` | same, also at keyframe 4081 (163.2 s) |
| Pixel shape the Matroska track states | DisplayUnit 3 (aspect ratio), display 370 x 287, which ffprobe shows as SAR 99900:100163, DAR 370:287 | same |
| Colour | range tv, matrix/transfer/primaries unknown, chroma location left | same |
| Writer | Lavf62.13.100 | same |
| Keyframes near the cut (file B) | | 162.0 s, 163.2 s, 164.4 s; frames 4109 to 4110 are 164.32 s and 164.36 s |

34364:34627 has terms far above 100, so `setsar` rounded it to 99:100 and the check failed. This is the whole cause.
(The video and the container disagree by about 0.5% here, 1.2828 against 1.2892 as a picture shape; MKV players
follow the container. That is a property of the files, not something this app caused, and it does not affect the fix.)

**Which kinds of source signalling break, measured with build 70's own `encode_lossless_run` on generated MKV clips**
(re-compressing the 2 pictures before a keyframe):

| Clip | Inside the video (VUI) | Container | Build 70 | With the fix |
|---|---|---|---|---|
| A | pair 118:81 (ITU PAL 16:9) | 118:81 | **fails** | exact (255, 118:81) |
| B | pair 64:45 | 64:45 | passes | exact |
| C | table entry 13 (160:99) | 1:1 | **fails** | exact (idc 13) |
| D | nothing stated | nothing | passes | exact (nothing) |
| D2 | nothing stated | 16:9 (64:45) | passes, but **writes 64:45 into the video** (the container's value leaks into the new pictures) | exact (nothing stated) |
| E | table entry 1 (1:1) | 16:9 | passes | exact |
| H | table entry 14 (4:3) | 1:1 | passes | exact |
| K | pair 118:81 | 1:1 | **fails** | exact |
| L | pair 5760:4739 (ITU NTSC 16:9) | 5760:4739 | **fails** | exact |
| M | table entry 14, 1440 x 1080 10-bit (HDV-style upscale) | 4:3 | passes | exact |
| N | mimic of the owner's files: 2792 x 2160, chroma left, pair 34364:34627 | 107:83 | **fails** | exact |
| P | pair 128:90 (not reduced) | 64:45 | passes, but **writes 64:45** | exact (128:90) |
| Q | pair 4:3 (idc 255) | 4:3 | passes, but **writes table entry 14** | exact (255, 4:3) |
| negative control | pair 118:81, encoder forced to write 1:1 | | | **refused**, as it must be |

So: any pair with a term above 100 fails (common for DVD-derived, cropped, upscaled and ITU-exact material), and three
more cases pass while quietly changing the statement. The existing test (#215 point 3, `tests/test_lossless.py`) used
64:45, under 100, which is why it never caught this.

**The real file with the fix.** The fixed function (a scratch copy) was run on source file B's
real cut (frames 4109 to 4110, keyframe 4081 before, 4111 after), reading only that window: **it succeeded in 4.9 s**,
every check passed (the copied per-picture data, every `SAME` field, the exact pixel shape statement (255,
34364:34627), and the picture-by-picture hash identity with the source). The 2-frame result was in a temporary folder
that was deleted. So **with the fix this join's clip 2 starts exactly**; the rest of the join (assembly with mkvmerge,
the final checks) was not run.

**The 7 minutes.** Build 70's `_own_pixel_shape` calls `picture_shapes.runs_of` with `raw=`: it decodes every keyframe
of the whole file through the container AND pipes the whole video track (36 GB here) through a raw-stream ffprobe,
just to learn one keyframe's pixel shape. The fixed path reads one packet's headers instead. Same window, same steps
otherwise: 4.9 s against 6 min 54 s. (Inference from the code and the two timings; not profiled separately.)

## 3. The fix (design; never weakens verification)

1. **Read the exact statement, not a rounded value.** New `lossless.aspect_signals(ffmpeg, path, index, seek,
   frames)`: runs `ffmpeg -v debug [-ss seek] -i path -map 0:index -c copy -bsf:v trace_headers [-frames:v n] -f null -`
   and returns, for every sequence header (SPS) read (the stored setup data first, then any in the packets), the tuple
   `(aspect_ratio_idc, sar_width, sar_height)`, with idc 0 where `aspect_ratio_info_present_flag` is 0. (H.265 clause
   E.3.1: when `aspect_ratio_idc` is not present it is inferred to be 0, "unspecified"; so "absent" and "idc 0" are the
   same statement by definition, which is why they share one value. This is the only equivalence.) The trace line is
   `<bit position> <name> <bits> = <value>`: the field name is the 4th item from the end. (A first draft read
   the 3rd and silently found nothing; the negative-control test below exists to catch exactly that.)
2. **Source statement at the keyframe.** Seek to `first_key` and read 1 packet. Every SPS seen there must give the same
   tuple; otherwise refuse ("more than one pixel shape statement at the keyframe").
3. **Tell x265 exactly that, and stop FFmpeg passing its own.** Add `setsar=0` to the filter chain (so the libx265
   wrapper passes no ratio; otherwise the container's value leaks in, case D2). Then add to `-x265-params`:
   - idc 0: nothing (x265 then writes no aspect fields, measured);
   - idc 1 to 16: `sar=<idc>` (writes the same table entry, measured for 1, 13, 14);
   - idc 255 with both terms above 0: `sar=W\:H` (the colon escaped for FFmpeg's option parser; measured: writes the
     pair unreduced, e.g. 128:90). If `W:H` is spelled like one of x265's table names (`1:1`, `4:3`, `160:99` ...),
     x265 would turn it into the table entry, so write it with a leading zero (`04\:3`), which x265 reads as a pair
     (measured: writes 255, 4:3);
   - anything else (idc 17 to 254, which H.265 reserves, or a pair with a 0 term): raise "the pixel shape statement
     cannot be written again by the encoder" (x265 refuses these itself: "Sample Aspect Ratio must be 0-16 or 255").
4. **Verify exactly.** Remove `sample_aspect_ratio` from `SAME` (its ffprobe text is a rounded, container-coloured
   value) and add: `set(aspect_signals(ffmpeg, run)) == {source tuple}`, else raise the same message as today. This is
   stricter than before: the old check ignored 1:1 and 0:1 and compared values, the new one compares the statement
   field by field (only "absent" = "idc 0", by the standard's own definition).
5. **Remove `_own_pixel_shape`** and its whole-file read from `encode_lossless_run` (the statement now comes from the
   keyframe's own headers). `picture_shapes.runs_of` stays for its other users.
6. Other `SAME` fields are unchanged. Measured on the mimic clip: chroma location left, Main profile, 2792 x 2160
   all match; on the real file every field matched.

## 4. The join check predicts it, and asks before a long join

`recompression_forecast` (`src/engine/remux_helper.py`) today asks only `lossless.uncopied_data`. Add, in `lossless.py`, a
cheap header-only function `unwritable_setup(ffmpeg, source, index, first_key, frame, pix_fmt)` that returns plain
names of what the encoder cannot reproduce, using the same rules as the encoder (one source of truth):
- `x265_aspect(...)` raises (reserved idc, a 0 term): "a pixel shape statement the encoder cannot write";
- more than one statement at the keyframe: "more than one pixel shape statement";
- the source's `pix_fmt` is not in libx265's supported list (`ffmpeg -h encoder=libx265`, read once and cached):
  "a pixel format the lossless encoder cannot write".
`recompression_forecast` joins these to `found`, so the clip's forecast says, before the join, "Frame N is not a
keyframe, and the pictures to re-compress carry <name>, so this section starts K frame(s) early, at keyframe M." For
the person to be asked rather than told afterwards: where a forecast entry turns an exact start the person asked for
into a keyframe start, the join check shows it as an item to agree to (the existing approval flow; D-102's rule that an
approval covers only what was predicted is kept), with the choices "Start at the Keyframe" and "Cancel". The builder
confirms how the check's existing items are presented and uses that, adding no new kind of dialog.

What remains unpredictable after this: a failure of the picture hash comparison (would mean an encoder or decoder
fault) and data found only while copying; those keep today's behaviour (fall back to the keyframe start, notice E).

## 5. Work package WP-SAR (build: Sonnet, Medium effort; review: Opus, High effort)

Files: `src/engine/lossless.py`, `src/engine/remux_helper.py` (`recompression_forecast` only), `tests/test_lossless.py`, a new
decision file, `docs/USER_GUIDE.md` only if it describes when an exact start falls back (check; change only if untrue).

Steps: implement section 3 and section 4 as written; keep every existing check.

Tests (generated clips only, 320 x 180 or smaller, a few seconds; libx265 needed, skipped with a reason if absent):
1. Parametrised over the statements: nothing; idc 1; idc 13 (160:99); idc 14; pair 64:45; pair 118:81; pair 128:90
   (unreduced); pair 4:3 with idc 255; pair 34364:34627; pair 5760:4739. For each: `encode_lossless_run` succeeds and
   `aspect_signals(run)` equals the source's tuple exactly (idc, width, height).
2. The container says something else (MKV display set to 16:9 by remuxing with `-aspect`) for "nothing stated" and for
   pair 118:81: the run states exactly what the video stated (proves the container's value no longer leaks).
3. Negative control: patch `x265_aspect` to return `sar=1:`; the run must raise "differ in sample aspect ratio".
4. Parser control: `aspect_signals` on a clip stating pair 118:81 returns `[(255, 118, 81), ...]` (not empty, not 0);
   on a clip stating nothing returns only `(0, 0, 0)`.
5. `x265_aspect`: idc 0 gives ''; 13 gives `sar=13:`; (255, 4, 3) gives the leading-zero form; (255, 0, 1), idc 17
   and idc 254 raise.
6. Forecast: a clip whose statement is reserved cannot be made with x265; make it by patching the stored setup data
   bits, or (simpler) test `unwritable_setup` with `aspect_signals` patched to return `(200, 0, 0)`: the forecast entry
   becomes a keyframe start with the named reason and is shown as an item to agree to.
7. Speed: `encode_lossless_run` on a 60-second generated clip must not read the whole file: assert that
   `picture_shapes.runs_of` is not called (patch it to raise).
8. The existing #215 test keeps passing (rename it to say "states exactly").

Review checklist (Opus): no rounding anywhere on the path (no `setsar` with a ratio, no `Fraction` conversion of the
statement); `sample_aspect_ratio` no longer compared through ffprobe text; the only equivalence is absent = idc 0;
the forecast and the encoder share `x265_aspect`; no source file is written to; tests never use media outside their
temporary folder.

## 6. Decision text (draft; number: next free, 142 at the time of writing, as 141 is taken on
`fix/join-space-and-output-names`; re-check before writing)

**D-142 · A re-compressed start states the source's pixel shape exactly as the source states it**
**Date:** 2026-12-04  **Status:** in force
**Question:** An exact MKV HEVC start failed its own check ("differ in sample aspect ratio") on a source stating the
pixel shape 34364:34627. How must the re-compressed pictures state the pixel shape, and how is it checked?
**Answer:** Applied from the owner's principles (keep the source exactly; never weaken a check). The cause was FFmpeg's
`setsar` filter, which rounds any ratio with a term above 100 (default `max=100`), so the encoder wrote 99:100. The
re-compressed pictures now carry the source keyframe's own statement field by field (none, a table entry, or a pair,
unreduced), passed to x265 directly, and FFmpeg passes none of its own. The check compares the statement field by field;
the only equivalence is "not stated" = "unspecified" (H.265 E.3.1). A statement the encoder cannot write is found by the
join check from the headers, before the join, and the person agrees to the keyframe start or cancels.
**Rules out:** rounding the pixel shape; comparing it through FFprobe's text or the container's value; reading the
whole file to learn one keyframe's shape.
**Where:** `src/engine/lossless.py`, `recompression_forecast` in `src/engine/remux_helper.py`; `tests/test_lossless.py`.
**Supersedes:** nothing (refines how #215 point 3 is met).
**Issue:** (new issue)

## 7. Tracker text (new issue)

Title: Exact MKV HEVC start fails "differ in sample aspect ratio" when the pixel shape has a term above 100
Body: Build 70. A join's clip 2 promised an exact start (re-compress 2 frames) and fell back 28 frames to the
keyframe. Cause: `lossless.encode_lossless_run` sets the shape with FFmpeg's `setsar`, whose default `max=100` rounds
34364/34627 to 99:100; the check then refused. Also: a source that states nothing gets the container's value written
in, an unreduced pair or a pair equal to a table entry is restated differently, and the shape is learned by reading the
whole file (about 7 minutes on a 36 GB file; 5 seconds with the fix). Fix and tests: WP-SAR in the plan. Verified on
the real file (headers and the cut window only, owner's permission): with the fix the start is exact and every check
passes. Decision: D-142 (draft).

## 8. Confirming on other files (header only)

To see what a file's video states and what its container states, without reading media data:

```
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,sample_aspect_ratio,display_aspect_ratio,chroma_location -of default=nw=1 FILE
ffmpeg -v debug -i FILE -map 0:v:0 -c copy -bsf:v trace_headers -frames:v 1 -f null - 2>&1 | grep -E 'aspect_ratio_info_present_flag|aspect_ratio_idc|sar_width|sar_height'
mkvmerge -J FILE   (video track: display_dimensions, display_unit)
```
A pair with a term above 100 in the second command predicts the build 70 failure.
