# Plan: optional Trim in the Remux workflow (MeedyaMuxer)

**Closed:** published (D-154 to D-157); #322 closed.

Owner request, 6 December 2026: "Can we include optional Trim functionality to the Remux workflow as well?, provided it
allows us to keep source audio formats especially things like spatial/matrixed audio etc".

Planned on Opus at high effort, one pass, read-only, against the `MacRemuxHelper-apac` worktree (branch
`fix/join-space-and-output-names`, HEAD `0769fb5`, release candidate v0.23.0 build 71). The decision register was
searched first (D-001 to D-153). Nothing in it covers trimming inside Remux, so the rules below are **applied from
existing decisions and the owner's principles**. No question needs the owner (section 8).

---

## 0. Summary in plain words

- **A trim in Remux is a one-clip join followed by an ordinary remux.** The Joining code already cuts a section from
  one file. It copies every audio packet byte for byte and checks each copied packet against the source by its hash
  (D-093). It also moves chapters to their new times, cuts subtitles, keeps the recording date (D-085) and uses the
  agreed start methods (D-040, D-074). The Remux tab gains a **Trim…** button that opens the existing trim player on the
  selected file. The worker cuts the chosen section into a staged file in the output format, then runs the existing
  remux on that staged file with every remux option the person chose. A job with no trim does not change at all.
- **Audio is never re-encoded by a trim.** Every kept sound packet is the source's own packet. Spatial and matrixed sound
  therefore stays what it was: Dolby Atmos (E-AC-3 and TrueHD), DTS:X, DTS-HD MA, Auro-3D, Pro Logic, DTS Neo, Dolby
  Surround and ambisonics. Formats whose cut cannot be made safely are refused with the reason: IAMF, MPEG-H, AC-4, ASAF
  and Apple spatial audio (APAC) until its own Apple route is built (package T8).
- **A trimmed file is always a new file.** Replace Original and Move Original to Trash are switched off for a trimmed
  job, because the part that was cut away would otherwise exist only in the Trash or nowhere.
- **Today's workaround:** put one file alone in the Joining tab, set Start and End, and press Join Clips. This already
  makes a trimmed MKV, MP4 or MOV through the same code. It offers none of Remux's track and metadata options.

---

## 1. What exists today (facts, read from the code)

| Piece | Where | Reuse |
|---|---|---|
| Section planning: video cut at keyframes, exact ends, sound kept by whole packets, TrueHD from a major sync, AAC priming packets kept | `plan_clip_trim`, `section_sound`, `sound_between`, `from_major_sync`, `keep_priming_packet`, `plan_exact_start` in `src/engine/remux_helper.py` | as is |
| Cutting one clip to a staged MKV with packet-hash proof | `trim_join_clip`, `read_clip_packets`, `hash_kept`, `seek_window`, `scan_join_packets`, `verify_join_packets` | as is |
| Exact starts (lead-in for MP4/MOV, lossless HEVC re-compression), chosen per output | `exact_starts.choose_start_method`, `join_start_choices`, `src/engine/exact_sections.py`, `src/engine/lossless.py` (D-071, D-072, D-074) | as is |
| Opus pre-roll in a lone MKV cut | `opus_pre_roll`, `prepare_opus_section`, `set_opus_pre_skip` (D-094) | as is |
| One-clip join end to end, nested inside another job | `run_join_job(job, nested=True)`; already called by `copy_spliced` for spliced TV recordings; `append_join_clips` has a `len(sources) == 1` path; the Swift `joinClips()` allows one clip | the engine of the cut stage |
| Chapters re-timed, first chapter moved to zero in MP4/MOV (D-090) | join chapter code | as is |
| Recording date and place kept as stated, with a Run Log note | `trimmed_detail_note` (D-085) | as is |
| Space estimate by largest stage, re-checked before each large stage, early release | `join_space_estimate`, `require_room`, `join_space.release_staged` (D-141, D-142, D-153) | extend by one stage |
| Progress with steps and honest time left | `src/engine/job_progress.py` (D-146) | add weights |
| Output names, patterns per workflow | `src/engine/output_names.py`, `src/apple/OutputName.swift` (D-143) | one new pattern |
| Trim player (frame stepping, start-method menu, Time/Frame) | `TrimPlayerView` in `src/apple/TrimPlayer.swift`; takes a `[JoinClip]` list, a unit, a destination extension and closures | as is, with one clip |
| Remux job | `RemuxJob` (Swift) → `run_native_job` → `remux(...)` | gains `trim` |
| Matrix and spatial recognition | `audio_preservation_status`, `scan_stereo_bitstream`, `eac3_stereo_mode`, `is_spatial_audio`, `is_ambisonic`, `needs_spatial_render`, `is_lossless_source` | used by the audio gate |
| Apple frameworks copy (APAC safe) | `src/apple/AppleAudioCopy.swift` (`copy … audio|all`, `decode`) | gains a time range in T8 |

Refusals in the cut code today, which matter for Remux users (`trim_join_clip`, `read_join_inputs`):
picture subtitles (PGS, VobSub, DVB); more than one video track; attachments and cover art; APAC (`refuse_apac`);
pictures hidden by edit lists (D-068) and several-stretch sound (D-070); spatial video with two views (D-082); tracks
other than video, audio and subtitles (iPhone timed data); a file that does not begin on a keyframe.

Gaps found while reading. Each gets a tracker issue (section 9):
- Nothing in `src/` reads or writes the MP4 `dec3` box. Its JOC fields are what Apple devices use to show "Dolby Atmos"
  for E-AC-3. Nothing handles `SA3D` either, the MP4 box that marks ambisonic sound. Whether FFmpeg keeps them through
  a cut or a remux has never been measured.
- A cut FLAC track keeps the source's STREAMINFO. Its total-sample count and MD5 then describe the whole original
  recording, not the cut.
- The README says "TrueHD clips often cannot be trimmed yet". Package P14 (`from_major_sync`, `tests/test_truehd_cuts.py`)
  may have made that untrue. Check it in T9 and correct it.

---

## 2. Design: how a remux with a trim runs

### 2.1 Flow (worker, `run_native_job`)

1. **No trim, or a trim with blank Start and End (D-011): nothing changes.** The job takes today's path byte for byte.
   T2 includes a test for this.
2. **Gate (before anything is written).** The worker refuses the job with a plain reason, before writing anything, when:
   - the output is not MKV, MP4 or MOV. Audio-only outputs and WebM are not trimmed in this version (issue);
   - Replace Original or Move to Trash is set. The app never sends these, but the worker checks anyway;
   - the source has several channels (programmes) and the job keeps more than one;
   - the audio gate (section 3) says no for a kept track;
   - a refusal of the cut code applies that this plan does not lift (list above, minus what T3, T6 and T8 lift).
3. **Space.** need = max(the cut stage's largest stage, from `join_space_estimate` for one clip; the staged cut plus
   the remux's own largest stage on a file the size of the section). It is asked before the job and again before
   the remux stage (`require_room`), as D-142 does for joins. The message names the drive, the step and the amount.
4. **Cut stage.** `run_join_job({'sources': [source], 'trims': [trim], 'destination': staged, …}, nested=True)` writes
   to a staging folder beside the output (`job_control.staging('.meedya-trim-', …)`):
   - the staged file has the **final output's container** (MKV for MKV, MP4 for MP4, MOV for MOV). The start method is
     then chosen exactly as for a join to that format (D-074), with the Joining settings and the trim player's Start
     method menu. A lead-in made for MP4 or MOV is never fed into an MKV (D-068);
   - Auro-3D marks (`auro`, `auroDetected`, `auroUnchecked`) and the agreed losses are passed through unchanged;
   - fast start is skipped for the staged file, because the remux stage writes the final layout (D-116);
   - `run_join_job` must **return** what the remux stage needs: the real start used (`shown_from`), the end
     (`until`), the method and the notes. Today it only logs them. This is a small refactor in T1.
5. **Remux stage.** The existing `remux(...)` (or `copy_plain`, whichever route the job takes today) runs with
   `source = staged cut` and every option of the job. New argument `details_from = original`. File-level tags,
   recording details (D-032, D-046), attachments and cover art (T3) are read from the original wherever the cut lacks
   them. Track details are compared with the original as well as with the cut, so that a loss in the cut stage is
   found and written back (D-046) or listed (D-113).
6. **Publish.** It publishes only after both stages' checks pass. The staged cut is released once the remux output is
   verified (`release_staged`), and on any failure or Stop the staging folder is removed (D-147 rules). Nothing is
   ever written over an existing file (D-143, D-086).

Why cut first and remux second, not the reverse. Everything the remux works out over time then sees the final
timeline: trickplay thumbnails, Dolby Vision made from HDR10+, subtitle sidecars, OCR and edited chapters. If the order
were reversed, they would be computed for the whole file and come out wrong after the cut. Each stage keeps its own
checks.

### 2.2 Rules for each topic

| Topic | Rule (source of the rule) |
|---|---|
| One input | One file per trimmed job. The range is stored per file in the Remux list and per job in the queue. |
| Range | Time to the millisecond or frame number, Time/Frame chooser, blank = file start / file end (D-011). Start method per D-074; the trim player's Start method menu works as in Joining (D-040, D-047, D-050, D-071, D-072). |
| Chapters | Re-timed by the cut: the chapter in force at the start begins at zero and keeps its name; chapters after the end are dropped; MP4/MOV move a later first chapter to zero (D-090, D-091). Editions and nested chapters stay in MKV (D-013, D-058). **Chapters edited in the chapter editor** are on the original's timeline: the worker shifts them by the real `shown_from` and keeps those inside the section, with the same rule (new `retime_chapter_document`, T2). Chapter pictures stay with their chapters (D-126). |
| Subtitles | Text subtitles cut as in joins; a cut through an on-screen subtitle is refused with the time and "move the Start or End" (`subtitles_between`). Picture subtitles (PGS, VobSub, DVB) are allowed in a lone cut by T6 under the same rule; until T6 lands they are refused with the existing message. |
| Attachments, cover art | Kept (T3). The cut stage leaves them out; the remux stage adds them back unchanged from the original: MKV attachments (fonts and other files) with their names, types and identifiers; MP4/MOV cover art byte for byte (CORRECTED in section 11: as built, cover art in MP4/MOV is refused, and only MKV attachments from an MKV into an MKV are kept). They are not timed, so a trim cannot affect them. |
| Metadata | Everything is kept (D-044). Losses the cut stage would cause are predicted and shown with the remux's own list, in one notice, and are approved once (D-102, D-113). A detail lost and writable is written back (D-046). |
| Recording date and place | Kept as stated; the Run Log says it tells when the whole recording began (D-085). |
| In place vs new file | **Always a new file.** Replace Original and Move Original to Trash are greyed while a trim is set, with the reason in the help text. (Applied from "never lose the only good copy" and D-030's precedent for outputs that hold less than the original.) |
| Web-optimised | The final MP4/MOV follows the setting "Make MP4 and MOV files web-optimised" (D-116); the staged cut is not made fast start. D-122 (edits in place) does not apply: a trim never edits in place. |
| Output name | New pattern "Trimmed remux", default `<name>_trimmed.<extension>`, used for every trimmed job whether or not the format changes; shown and editable before the job; numbered if taken; never replaces (D-143). Settings → Output Names lists it. |
| Progress | Two weighted steps: "Cutting the section" (weight = section size; x2 for MP4/MOV, which pass through an MKV) and the remux's own steps on the section size. The percentage never goes back; time left only when measured (D-146). |
| Stop | Stop works in both stages; nothing half-made is left; the original is never touched (D-153). |
| Queue and Run Queue | The range and start method travel in the job (`trim`). Questions are asked when the trim is set (the one-clip join check: start forecast, pixel-shape question D-144, predicted losses), never during a batch; a batch job that would need a new question stops with its reason, as batch jobs do now. |
| Auro-3D | Protected exactly as now (D-012, D-051, D-052, D-069): the marks follow the track through the cut (same track order is kept in the stage), and the remux stage's conversions still refuse lossy or lower-precision output of a protected track. |
| Conversions the person chose | AAC, ALAC, FLAC and Pro Logic II companions, and other approved conversions, are made from the trimmed sound by the remux stage as they are today. A trim never adds a conversion. |
| Options that need the whole file | QuickTime recordings that the app copies whole with Apple's frameworks (timed data, spatial audio, two-view video; D-032): trimmed only by T8; until then the Trim button is greyed for them with the reason. |

---

## 3. Audio formats: what a cut keeps, what it can break, what the app does

The rule for every format: **kept packets are the source's own bytes, proven by hash; nothing is decoded and written
again.** The table says where a packet-copy cut is safe, what is at risk at the two cut points, and the action.
"Copy" means copy exactly and say any start offset in the Run Log; it never asks.

| Format | Packet-copy cut keeps it intact? | What a cut can break | Action |
|---|---|---|---|
| **Dolby Digital Plus with Atmos (E-AC-3 JOC)** | Yes. Each E-AC-3 frame (up to 1536 samples, 32 ms) holds its own JOC and object data (EMDF) and is decodable alone; FFmpeg's packet holds the independent and dependent substreams together, so no substream is split. | Start: a renderer may play the 5.1/7.1 bed for the first frame or two until it has object data (the same as seeking; unmeasurable here). Sound may start up to one frame after the picture, in step by timestamps. **MP4/MOV:** the `dec3` box's JOC fields could be dropped by FFmpeg's export, after which Apple devices stop labelling the track Atmos even though the stream still carries it. | Copy. T5 compares the `dec3` box of the output with the source's (MP4/MOV source) and writes the source's back if it differs (D-046), else refuses for MP4/MOV with the reason; MKV is unaffected. |
| **Dolby TrueHD with Atmos** | Yes, from a major sync. Access units (1/1200 s) restart only at a major sync, which also carries the Atmos substream setup; `from_major_sync` already starts there. | Start: sound begins at the first major sync at or after the cut, up to about 13 ms of silence after the first picture (run plan section 2 point 4). End: any access unit. MOV cannot hold TrueHD; MP4 holds it only as FFmpeg's experimental form (unchanged behaviour). | Copy; the Run Log gives the silence length. MOV output refused for TrueHD as today. |
| **Dolby Digital (AC-3)**, incl. Surround EX and Dolby Surround flags | Yes; every frame is independent and carries its own `dsurmod`/`dsurexmod` flags. | Nothing beyond a start up to 32 ms late. | Copy. |
| **DTS, DTS-ES, DTS Neo-encoded, DTS 96/24** | Yes; 512-sample core frames are independent; matrix modes travel in every frame or in the waveform. | Start up to about 11 ms late. | Copy. |
| **DTS-HD Master Audio** | Yes in principle: each packet holds the core plus its lossless (XLL) extension for that frame. | Whether every frame is a clean restart point for lossless decoding is **not proven**. T5 checks it by decoding: FFmpeg decodes DTS-HD MA bit-exactly (A1, #38), so the cut's decoded sound is compared with the source's over the same samples. A mismatch past the first frame stops the job. | Copy, with that decode check on every DTS-HD MA cut. |
| **DTS:X** (DTS-HD MA with object extension) | As DTS-HD MA; object data travels per frame. | Object rendering after the start cannot be checked (FFmpeg ignores DTS:X objects). | Copy, the same decode check as DTS-HD MA; the guide says object rendering was not checked. |
| **Auro-3D** (inside 24-bit DTS-HD MA, TrueHD, FLAC or PCM) | Yes; Auro data sits in the low bits of the samples, in self-checking blocks, and every sample is kept. | A decoder plays the backwards-compatible 5.1/7.1 until the next whole Auro block (a fraction of a second at most). | Copy; protected as now (D-069); T5 runs the Auro-3D detector on the cut when the source was detected, and a detection that disappears stops the job. |
| **Matrixed stereo (Dolby Surround, Pro Logic I/II/IIx/IIz, Lt/Rt, DTS Neo:6 stereo)** in AC-3, E-AC-3, DTS, AAC, PCM or FLAC | Yes; the surround is in the waveform and, for AC-3/E-AC-3/DTS, in per-frame flags. | Nothing; a Pro Logic decoder re-settles its steering within milliseconds, as after any edit. | Copy. T5 compares `audio_preservation_status` and `scan_stereo_bitstream` of the source and the cut; a change stops the job. |
| **Ambisonics** (first and higher order) in Opus (mapping family 2/3), AAC, FLAC or PCM | Yes for the samples. | The marking that says "ambisonic", not the sound: MP4's `SA3D` box and the channel layout. Opus also needs pre-roll (below), and its channel mapping table must survive (only bytes 10–11 of OpusHead may change). | Copy. T5 checks the output's channel layout still says ambisonic and, for MP4/MOV sources, that `SA3D` is kept or written back; otherwise refuses with the reason. |
| **Multichannel PCM** | Yes; packets are independent. | Channel layout or mask in containers that do not state one (an existing remux matter, D-028). | Copy; the layout is compared before and after. |
| **FLAC** | Yes; frames are independent. | STREAMINFO still states the original's total length and MD5, which become wrong. | Copy; T4 sets the total-sample count to the kept count and the MD5 to zero ("not stated", allowed by the FLAC format) in MKV codec data and MP4 `dfLa`; the Run Log says so. |
| **ALAC** | Yes; frames are independent; the setup data holds no length. | Nothing. | Copy. |
| **AAC** (incl. HE-AAC) | Yes with priming: a frame needs the one before it. | Start: the extra packets kept before the cut (D-075) are marked to skip (MP4/MOV edit list, declared skip in MKV). | Copy; existing behaviour. |
| **Opus** | Yes with pre-roll. | MKV: 80 ms pre-roll kept and the start skip set (D-094). MP4/MOV: no pre-roll is kept, and the existing start-offset check may stop the job; MOV cannot hold Opus. | Copy as D-094; MP4/MOV as now. |
| **MP3, MP2, Vorbis** | MP3 frames may borrow bits from the frame before (bit reservoir); Vorbis overlaps frames. | A few milliseconds at the start may decode quietly or roughly. | Copy; the Run Log gives the true late start (D-094 point 5). |
| **Apple spatial audio (APAC)** | Not by FFmpeg (`refuse_apac`): FFmpeg cannot write it playably (D-026). | — | Refuse until T8; T8 cuts with Apple's own reader and writer (samples copied, Apple writes the edit that trims the priming), MOV/MP4 output only. |
| **ASAF** | Unknown format (D-026: waits for a real file). | — | Refuse with the reason. |
| **IAMF, MPEG-H 3D Audio, AC-4, Sony 360 Reality Audio** | Not known: these have their own random-access rules (AC-4 restarts only at its I-frames; IAMF carries setup units and pre-roll), and the app cannot check them. | — | Refuse with the reason ("this kind of sound cannot be cut safely yet; nothing was changed"). Issue to research. |
| **Any codec not listed** | — | — | Refuse (allow list, not deny list). |

Two checks that apply to every format, in T5:
- The kept packets' hashes equal the source's (already done by the join's checks, D-093).
- For each kept audio track, the codec, profile (e.g. "Dolby TrueHD + Dolby Atmos", "DTS-HD MA + DTS:X"), channels,
  channel layout, sample rate and bit depth reported for the final file equal the original's. A difference stops the
  job and nothing is published.

---

## 4. Owner-visible rules (plain English), defaults and settings

These go into the README ("Trim while remuxing"), the user guide and the in-app guide (D-039):

1. **Trim is optional.** In Remux, select a file and choose **Trim…** to open the player, or type Start and End. Leave
   them blank to keep the whole file, which is the default. A file without a trim is remuxed exactly as before.
2. **Your sound is never re-encoded by a trim.** Every piece of sound in the new file is copied from the original
   unchanged. That includes Dolby Atmos, DTS:X, DTS-HD Master Audio, Auro-3D, Pro Logic and other matrixed surround,
   and ambisonic sound. A conversion happens only when you choose one in the remux options, as now.
3. **Sound starts where its own format allows.** Some formats can only start at certain points. TrueHD starts at its
   next restart point, up to about 13 thousandths of a second after the picture. The Run Log says how much. Sound
   stays in step with the picture.
4. **What cannot be trimmed safely is refused, with the reason, and nothing is changed.** At present: Apple spatial
   audio (until its Apple-made trim is ready), and IAMF, MPEG-H, AC-4 and unknown sound formats.
5. **A trimmed file is always a new file.** Replace Original and Move Original to Trash are switched off while a trim is
   set, so the part you cut away is never lost.
6. **The picture is cut as in Joining.** A start between keyframes is exact where the video and output allow. Otherwise
   it moves back to a keyframe and the app says so. Settings → Joining (renamed **Trimming and Joining**) and the
   player's Start method menu apply to both. An end is exact unless reordered pictures prevent it.
7. **Chapters, subtitles, attachments, cover art and details are kept.** Chapters move to the new times, including
   chapters you edited. A subtitle on screen across a cut point stops the job and names the time. Recording date and
   place are kept as the file states them.
8. **Names.** A trimmed file is called `<name>_trimmed.<extension>` by default. You can change that before the job, or
   change the pattern in Settings → Output Names.

Settings, all with the safe default:
- Settings → Output Names → **Trimmed remux** pattern, default `<name>_trimmed`.
- Settings → Joining is renamed **Trimming and Joining**, and its start-method settings apply to both. Key names
  stay the same, so earlier choices carry over.
- No new audio setting. Copying is the only behaviour and needs no switch.

Decision records to write (next free numbers at writing; the other agent may take some first, so renumber at write
time). Each record says "applied from the owner's principles and the named decisions, not asked":
- R1 Remux may trim one file. It works as a one-clip join, then the remux, with the same cut rules (from D-011, D-034,
  D-040, D-074, D-085). Issue: new "Trim in Remux".
- R2 A trim never re-encodes sound. The per-format action table in section 3, with the allow list and refusals (from
  D-002, D-012, D-018, D-026, D-069, D-094).
- R3 A trimmed job always writes a new file. Replace Original and Trash are off (from D-030 and "never lose the only
  good copy").
- R4 The output name pattern `<name>_trimmed` and the shared start-method settings (from D-143).

---

## 5. Tests

Everything here is generated. The owner's real Auro-3D sample (the 4K Blu-ray MKV used for A1, #38: two DTS-HD MA
Auro-3D tracks and one TrueHD Atmos track) may be read, read-only, with outputs written to a scratch folder, as A1 did.
No other real spatial sample is available.

Generated fixtures (FFmpeg, `tests/media_fixtures.py`, `tests/auro_fixtures.py`, `tests/apac_fixture.swift`):
- AC-3 and E-AC-3 5.1 and 7.1 (E-AC-3 7.1 has a dependent substream), with `-dsur_mode on` / Dolby Surround EX flags;
  stereo Pro Logic II made with `aresample=matrix_encoding=dplii` in AC-3, AAC and FLAC.
- TrueHD 5.1/7.1 (`-strict -2`), DTS core (`dca -strict -2`), FLAC and PCM 7.1, ALAC, AAC-LC and HE-AAC, Opus stereo
  and Opus ambisonic (mapping family 2, 4 channels), FLAC and PCM first-order ambisonic, MP3, MP2.
- Auro-3D-patterned 24-bit PCM and FLAC (existing `auro_fixtures.py`).
- APAC first-order ambisonic (existing `apac_fixture.swift`), and for T8 an H.264/HEVC + APAC + AAC MOV made with
  AVAssetWriter.
- Video: H.264 with and without B-frames, HEVC 8/10-bit; files in MKV, MP4, MOV; with chapters (editions and nested
  in MKV), text subtitles, PGS (T6), fonts and cover art (T3).

Tests per package (Python `unittest`, scratch HOME and TMPDIR as now; Swift window-less checks):
- An untrimmed job's arguments and outputs are unchanged (golden comparison of the job path taken).
- For each audio fixture × output (MKV, MP4, MOV where it can hold it), with starts on and off keyframes and an end:
  kept packet hashes equal the source's; profile, layout, rate and depth equal; sound start offset equals what the Run
  Log says, within 1 ms; for lossless formats the decoded cut equals the decoded source over the same samples (after
  the first frame for DTS-HD MA); `scan_stereo_bitstream` and `audio_preservation_status` equal; the Auro detector still
  detects; `OpusHead` mapping bytes unchanged; FLAC STREAMINFO count right and MD5 zero.
- Refusals: APAC (before T8), IAMF (if FFmpeg can mux a fixture; otherwise a probe-shaped fake), unknown codec,
  Replace Original or Trash with a trim, audio-only output with a trim, WebM, several programmes, subtitle across the
  cut; each says the reason and writes nothing.
- Chapters: re-timed source chapters and edited chapters; first chapter at zero in MP4/MOV; editions kept in MKV.
- Attachments and cover art identical (bytes, names, MIME types) after a trimmed MKV and MP4 remux.
- Recording date kept and the note logged; fast start on and off; output name `_trimmed`, numbered when taken; space
  estimate and re-check; Stop in each stage leaves no file; progress never goes back.
- Swift: Trim button state, greyed Replace/Trash with reasons, job JSON carries `trim`, queue summary shows the range,
  trim player opened with one clip (`tests/player_layout_check.swift` pattern).
- Real sample (read-only): cut the TrueHD Atmos and both DTS-HD MA Auro-3D tracks at three points; packet hashes,
  profiles, bit-exact decode after the first frame, Auro detection on the cut.

**Stays unverified (say so in the guide and the issue):** Atmos object rendering after a cut, for E-AC-3 JOC and
TrueHD (there is no Dolby renderer here; only the packets and the core sound can be checked); E-AC-3 JOC at all (no
sample, and FFmpeg cannot make one); DTS:X object rendering; Auro-3D playback in a real decoder (detection only); real
iPhone APAC and spatial video; Pro Logic steering in a real decoder; playback on AV receivers, Apple TV and other
players. The app was not launched and nothing was played, unless a package says it was.

---

## 6. Packages for Sonnet builders (medium effort), in order

Sizes: S under about 200 changed lines, M 200 to 600, L over 600. Each package: tests in the same package, commit and
push to a working branch with "not yet reviewed" in the message, issue updated.

| # | Package | Size | Depends on | Review |
|---|---|---|---|---|
| T1 | `run_join_job` returns the cut facts (real start, end, method, notes) and accepts `staged=True` (skip fast start, skip output-name check, write into a given staging folder). A one-clip nested call is tested for MKV, MP4 and MOV. No behaviour change for joins. | S | — | Opus with T2 |
| T2 | Worker: `trim` in the remux job; the gate; space need and re-check; cut stage then remux stage with `details_from`; `retime_chapter_document`; progress weights; Stop; release of the staged cut; untrimmed path unchanged (golden test). | L | T1 | **Opus** (data safety, publish rules) |
| T3 | Attachments and cover art in a lone cut: the cut stage leaves them out and the remux stage puts them back from the original (MKV attachments with names, MIME types and UIDs; MP4/MOV `covr`). Joins of two or more clips still refuse them. | M | T2 | Opus with T5 |
| T4 | FLAC STREAMINFO correction after a cut (MKV codec data, MP4 `dfLa`), logged. Also used by joins, where the same fault exists. | S | T1 | Sonnet self-check, Opus spot-check |
| T5 | Audio gate and audio checks: allow list and refusals (section 3); before/after comparison of profile, layout, rate, depth, matrix status, ambisonic layout, Auro detection; DTS-HD MA decode comparison; MP4/MOV `dec3` and `SA3D` measured, written back from an MP4/MOV source where lost (D-046) or refused; Run Log lines per format. | M | T2 | **Opus** (the owner's main concern) |
| T6 | Picture subtitles in a lone cut: PGS (start a kept run only at an epoch start or acquisition point, refuse a cut through a shown subtitle), VobSub and DVB (each packet self-contained, refuse across a shown one). Joins still refuse them. | M | T2 | **Opus** |
| T7 | Swift: Trim… button and context-menu item in Remux; `TrimPlayerView` with one clip and the output format; Time/Frame; Start/End fields; Start method; Clear Trim; per-file range store (shared `ClipRange` type replacing `JoinRange`); Replace Original and Trash greyed with reasons; `RemuxJob.trim`; queue summary; output-name pattern "Trimmed remux"; Settings label "Trimming and Joining"; one loss notice that includes the cut stage's predicted losses (the one-clip join check, `run_join_check`, called when the trim is set or the format changes). | L | T2 (job format) | Opus with T2 |
| T8 | Apple route trim: `AppleAudioCopy trim <source> <destination> all <start> <end>` (reader time range, writer session at the start, samples copied, Apple's edit lists); used for APAC, two-view spatial video and recordings with timed data (D-032 whole copies), MOV/MP4 only; checks: hidden-picture check from the written index (D-068), `decode`, `apple_copy_losses`, APAC decode compared with the source region. | M | T2 | **Opus** |
| T9 | Documentation: README "Trim while remuxing" and corrected TrueHD sentence; `docs/USER_GUIDE.md`; `HelpGuide.swift` topic; decision records R1 to R4 and the README index; PROJECT_PLAN; HANDOFF; issues (section 9). | S | T2–T7 (T8 when done) | Opus read-through |

Order: T1 → T2 → T5 → T4 → T3 → T7 → T6 → T8 → T9. T4 can run beside T5. T7 can start once T2's job format is
fixed. A usable release needs T1–T5, T7 and T9. T6 and T8 widen what can be trimmed and may follow in a later build,
because each has a clear refusal meanwhile.

Version: new functionality raises the minor version (D-004).

---

## 7. Risks

1. **Two passes cost time and space** (about two to three times the section's size, briefly). The space check and
   early release cover it. An issue tracks skipping the remux stage when it would change nothing.
2. **Details lost in the cut stage** but kept by an untrimmed remux, especially MP4 → MKV → MP4 inside the join
   engine. Mitigation: `details_from=original`, the comparison against the original in T2, and one combined loss
   notice. An unpredicted loss stops the job (D-102).
3. **Atmos labelling in MP4 (`dec3`) and ambisonic marking (`SA3D`)** may already be lost by plain remuxes today. T5
   measures it. If the fault is general, it becomes its own issue for every remux and the trim does not wait for it.
4. **DTS-HD MA restart behaviour** is assumed, not proven. The decode check in T5 turns it into a measured stop.
5. **Large `run_native_job` and `remux` functions.** T2 must change the entry and the source only, and must not
   reorder the existing route logic. The golden test of untrimmed jobs is the guard.
6. **Track numbering between stages.** The cut stage keeps every track in the original order, so Auro marks, ALAC
   choices and HDR jobs keep their numbers. T2 asserts the stage's track list equals the original's (attachments and
   cover art apart, T3).
7. **Questions in a batch.** All questions are moved to the moment the trim is set. A batch job never asks; it stops
   with a reason.

---

## 8. Questions for the owner

**None.** The decision register and the owner's principles settle every point. These are recorded as applied, not
asked, and the owner may change any of them:
- Trimmed files are always new files; Replace Original and Trash are off for trims ("never lose the only good copy";
  D-030).
- Sound is never re-encoded by a trim. What cannot be cut safely is refused with the reason, never converted (D-002,
  D-018, D-026, D-069; "when unsure, change nothing").
- Trims use Joining's cut methods and settings (D-040, D-074). The settings page is renamed "Trimming and Joining".
- The default name is `<name>_trimmed.<extension>`, with a setting to change it (D-143; preferences become settings).
- Audio-only outputs and WebM are not trimmed in this version. That is an issue, not a question.

---

## 9. Tracker issues to open in the same sitting

- Trim in Remux (parent; T1–T9 as a checklist; links R1–R4).
- MP4 `dec3` JOC fields (Atmos label) and `SA3D` (ambisonic marking) after remuxes and cuts: measure, write back.
- FLAC STREAMINFO after cuts and joins (T4; also affects joins today).
- Trimming for audio-only outputs and WebM.
- Research cutting IAMF, MPEG-H, AC-4 and 360 Reality Audio.
- Skip the remux stage when it would change nothing (speed and space).
- README sentence "TrueHD clips often cannot be trimmed yet": verify and correct (T9).
- Real-sample checks waiting on the owner: E-AC-3 JOC, DTS:X, iPhone APAC with video, playback on an AV receiver.


---

## 10. What was built (build 72, branch `feature/remux-trim`, not yet reviewed)

T1 cut stage and one-clip join reuse; T2 audio allow and refusal lists and flag checks (D-154 to D-157); T5 chapter
retime and attachments; T4 FLAC length and checksum correction (#324); T3 MP4 `dec3` and `SA3D` handling (#323); T7 Swift
Trim button, player, `_trimmed` name, settings label; T6 PGS display-set cut (MKV to MKV, one clip). **T8 (Apple route
for APAC) was not built.** The refusal stays; a safe Apple-framework range copy needs a real APAC file with its decode
check, which no generator here can make. It is tracked in its own issue. T9 is these documents.

### Matrixed and spatial flags (owner addition, 6 December 2026), measured on generated files

| Format | Where the flag lives | mkv | mp4 | mov | Basis |
|---|---|---|---|---|---|
| AC-3 Dolby Surround, Surround EX, Headphone | dsurmod, dsurexmod, dheadphonmod in each frame | kept | kept | kept | generated by FFmpeg ac3 encoder |
| E-AC-3 Dolby Surround, Surround EX | same fields | kept | kept | kept | generated; frames with mixing blocks may read as unreadable (issue) |
| DTS ES (XCh), extension bits in core | core ext_audio bits | kept | kept or refused with reason | kept or refused with reason | synthetic: flag-patched frames of a generated DTS core |
| DTS-HD extension substream | sync 0x64582025 | kept | kept or refused | kept or refused | synthetic: appended substream marker |
| Atmos label in E-AC-3 (dec3 JOC) | MP4 dec3 box | n/a | refused if lost | refused if lost | FFmpeg regenerates dec3 and drops JOC bytes; cut stage detects it |
| Ambisonics SA3D | MP4 SA3D box | n/a | refused always | refused always | FFmpeg drops it |
| TrueHD (generated) | packets | trim done | not measured | not measured | #325 |

**Unverified (no sample, nothing claimed):** real E-AC-3 JOC, DTS:X, DTS-HD MA decode in the source region, Auro-3D,
Apple APAC with video, playback on a receiver. The DTS rows are synthetic and labelled so.


---

## 11. Corrections after the Opus review of 73aedd5

- Cover art: section 2.2 and the table above say cover art is kept in MP4/MOV; the code refuses it (attachments are kept
  only from an MKV into an MKV). The code is the truth.
- The packet proof for an MKV with attached files is made against the original before the cut (D-158).
- The worker modules of this package are now in the `BuildApp.command` copy list; `tests/test_build_module_list.py`
  keeps that list complete.
- The MP4 sound-box reader reads only the movie index; the AC-3 extended bit stream information is 14 bits.
- A trim that is set but cannot be used (sound-only output, whole-file copy) blocks the job and is said on the row.
