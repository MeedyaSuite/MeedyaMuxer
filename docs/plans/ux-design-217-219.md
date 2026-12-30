Design by Opus, 2 December 2026, for #217, #218, #219 and the main-window settings; implement in the package order below; decisions D-109 (recorded), D-113, D-114 and D-115 to be recorded with the packages. (The designer wrote D-110 to D-112; those numbers were taken by D-110 to D-112 of the R19-A fixes, so its three decisions are numbered D-113 to D-115 here.)

# Design report: loss notice (#217/#218), audio companions (#219, D-109) and settings on the main window

**Closed:** built (`80426b2c`, `671e44bb`, `de577214`) and published.

I worked read-only on a copy of the work tree at HEAD a76905a, on generated files only, with HOME and TMPDIR in a scratch folder. Nothing in the repository, the owner's media, Keychain or preferences was touched.

Labels used below: **verified here** (I measured it, on generated files only, with FFmpeg 9.0.2, Homebrew mkvmerge and macOS 27.2 AVFoundation), **from the code**, **unverified**.

---

## 0. What the measurements found

### Track names in MP4 and MOV (#217 point 5): these "losses" are false alarms

- **Verified here:** for a titled MKV track, FFmpeg writes the title into MP4 and MOV even in a plain copy, as the track's `udta/name` entry. The app's remux also writes it as the handler name, and so does `remux_helper.py` around line 3567 (from the code).
  - FFprobe reads both back.
  - Apple's reader shows the name as the track's title in MOV.
  - In MP4, Apple's reader finds the `name` entry but only as raw bytes, not as a title.
- **Verified here, end to end with the app's own worker** (`--job` with an empty approval list):
  - An MKV with titled tracks whose HEVC video states its chroma location itself was saved and verified as MP4 with nothing approved, so all four items the owner's dialog would have shown were false alarms.
  - The regional language (en-GB) was written back, and Apple's reader reads `extendedLanguageTag=en-GB`.
- **The cause (from the code):** `predicted_inventory_loss` lists a "title" for every titled track going to MP4 or MOV, without checking.
- **Also from the code:** the after-copy check `inventory.name_losses` accepts the handler name but not the MP4 `name` entry. The remux check near line 514 accepts both.
- **How to write titles back:** nothing new is needed for remuxes; they already write both places.
  - Joins: unverified. A builder test must show the joined MP4 or MOV keeps each title; if it does not, write `handler_name` and `title` the same way the remux does.
- **Unverified:** whether QuickTime Player or the TV app show track names in their menus at all. This needs a manual check on the owner's Mac (tracker issue below).

### Chroma location (where the colour samples sit relative to the brightness samples)

All three cases verified here:

| Case | MKV wrapper | The HEVC video itself | MP4 after copy (FFprobe and Apple) | Real loss? |
|---|---|---|---|---|
| A | top-left | top-left | top-left | No: false alarm |
| B | top-left | says nothing, so the decoder assumes "left" | left | **Yes** (the app's worker refused: "chroma location (topleft became left)") |
| C | left | says nothing | left | No: false alarm |

- **The prediction today (from the code)** names a loss whenever an MKV states any chroma location, which is why A and C are false alarms.
- **Reading what the video itself says is cheap (verified here):** copy the first picture as a raw stream and run FFprobe on it: `-map 0:V:0 -c copy -frames:v 1 -bsf:v hevc_mp4toannexb -f hevc pipe:1 | ffprobe -`.
- **Writing it back works for case B (verified here):** `-bsf:v hevc_metadata=chroma_sample_loc_type=2` puts the value into the video's own setup data. The decoded pictures are identical (same MD5), and both FFprobe and Apple's reader then read top-left. `h264_metadata` has the same option (from FFmpeg's filter list; not measured).
  - This changes one parameter set (a block of the video's setup data). The app's unit check would treat that as a lost parameter set, so verification must compare against the source passed through the same filter.
- **Unverified:** the effect on Dolby Vision files. The builder must test a DV 8.1 file.

### ALAC, FLAC and 7.1 sound (#219)

- **Verified here:** a 24-bit 7.1 source with a different tone on each channel, relabelled with `channelmap=map=FL-FL|FR-FR|FC-FC|LFE-LFE|BL-BL|BR-BR|SL-FLC|SR-FRC:channel_layout=7.1(wide)` and encoded with FFmpeg's `alac`, gives decoded samples identical to the source through the same map, in MKV, MP4 and MOV.
- **Verified here (Apple's decoder, rendering to an ordinary 7.1 speaker layout):** the side surrounds are mixed into the front left, front right and centre speakers; the rear surrounds play from the side speakers; the rear speakers are silent. Real speakers are unverified. The owner's label ("side surrounds play from the front on Apple players") is accurate.
- **Verified here:** FLAC 7.1 in MP4 is bit-exact, and Apple renders every channel to the right speaker.
- **Verified here:** plain `-c:a alac` on a 7.1 source silently writes 7 channels (6.1(back)).
- **Verified here (from the code's own `companion_parameters`):** a 7.1 source plans a downmix to 5.1 and the queue skips it. A 5.1(side) source plans a speaker-label change, so a queued ALAC from it is also skipped. FFmpeg labels its own TrueHD 5.1 as 5.1(side) (verified here); real discs unverified. That is a separate existing gap: see the tracker list.

---

## PIECE 1: the loss notice (#217, #218, #176)

### 1.1 One list, used everywhere

The worker builds one list of loss items. That same list drives:
- the inspection,
- the dialog,
- the job's approval,
- the run log,
- the join check.

New module `src/engine/loss_items.py`. Each item carries:

| Field | Meaning |
|---|---|
| `id` | The approval key. It is today's phrase without the bracketed detail (what `predicted_name` returns), e.g. `video track 1: chroma location`. |
| `file` | The clip name (joins only). |
| `scope` | `track` or `file`. |
| `track` | Track number, counted from 1. |
| `trackLabel` | e.g. `Audio track 2 · English · Dolby TrueHD 7.1 (Atmos)`. |
| `kind` | One of the kinds in the table in 1.2. |
| `detail` | The plain name of the detail. |
| `value` | The value being lost, when there is one. |
| `effect` | One line saying what changes for a person. |
| `severity` | `unrecoverable`, `playback` or `cosmetic`. |
| `text` | The full line, used by both Copy List and the run log. |

Data flow:
- **Inspection** returns `lossItems: {format: [item]}`. This replaces `detailLoss`; the app's `lossless(for:)` reads the new field.
- **The job** sends `accept_metadata_loss` (the ids) plus `accept_losses` (the full items, only for the log).
- **Remove `INVENTORY_CLASS`** from remux approvals. The approval becomes exactly the ids shown.
- **Join check:** `run_join_check` returns `losses`, made of:
  - `join_detail_losses` items,
  - `predicted_inventory_loss(sources[0], …)` (the #218 fault),
  - the chapter-notice items,
  - the longer-sound items.
- **Join approval:** the app sends `acceptedLosses: [ids]` with `acceptDetailLoss`. `run_join_job` approves exactly those ids instead of recomputing the forecast.
- **Join advice (#218 minor point 1):** the refusal for a join says "choose MKV", not "agree to go on without them".

Making the predictions exact:
- **Titles:** never predicted for MP4 or MOV in remuxes. `inventory.name_losses` must also accept the `name` entry.
- **Regional language:** predicted only where the path cannot write it back. For MKV sources, read it with mkvmerge, because FFprobe shows only `eng`. Remuxes write it back (D-080). Joins to MP4 or MOV probably do not (from the code; unverified), so the row stays for joins.
- **Chroma location:** predicted only when the wrapper's value differs from the video's own statement **and** cannot be written back. That leaves a codec other than HEVC or H.264, or a video that states a different value itself. Joins keep the row until joins get the write-back.
- **Coverage test:** every phrase kind `inventory.losses` can produce has a prediction rule or an explicit "cannot be predicted" entry.

A loss found after the copy that was not shown stops the job, as D-102 already does for joins:
- Nothing is saved.
- The worker prints `MEEDYA_UNAGREED_LOSSES=<json items>`.
- The queue does not halt; it moves on to the next job.
- The stopped job's row offers **Review…**.

### 1.2 Severity, and the table the builder uses

The three levels, as defined in the dialog:
- **Cosmetic:** only a name, label or tag changes. The picture, sound and subtitles are exactly the same, and the Metadata tab can type it back in.
- **Affects playback or quality:** a player will show, play or choose something differently.
- **Cannot be recovered:** a recorded fact or hidden data this format cannot hold and this app cannot add back later. Only the original keeps it.

Sort order: Cannot be recovered, then Affects playback or quality, then Cosmetic. Within a level, by file and then by track number.

| kind | detail words | severity |
|---|---|---|
| title | Name | cosmetic |
| language-region | Regional language | cosmetic |
| language | Language | playback |
| chroma-location | Colour sample position (chroma location) | playback |
| field-order | Field order of interlaced video | playback |
| sound-start-delay | Start delay of the sound | playback |
| captions-flag | Closed captions flag | playback |
| film-grain-flag | Film grain flag | playback |
| file-tag | Tag "key" | cosmetic |
| chapters / chapter-sets | Chapters / Extra chapter lists | playback |
| programmes | Channels in one recording | playback |
| subtitle-left-out / subtitle-styling | Subtitle track / Styling of MP4 text subtitles | playback |
| reel-name, timecode-tag | Reel name / Time code detail | unrecoverable |
| recording-detail (device, lens, place, recorded on) | as named by `recording_details` | unrecoverable |
| matroska-structure (from `matroska_keep`) | as named | unrecoverable |
| unreadable | Recording details that could not be read | unrecoverable |

A loss of the video's own SEI messages or parameter sets stays a hard refusal that cannot be approved, as now.

### 1.3 Exact wording for typical rows

Each row is: track heading, then badge, detail and value, then a line starting "Not kept."

- **Name**
  - `Audio track 2 · English · Dolby TrueHD 7.1 (Atmos)`
  - `[Cosmetic] Name: "English (Dolby TrueHD with Dolby Atmos)"`
  - `Not kept. Players will show their own label, such as "English · 7.1".`
- **Chroma location**
  - `Video track 1 · HEVC 3840×2160 · HDR10`
  - `[Affects playback or quality] Colour sample position (chroma location): top-left`
  - `Not kept. Players will assume "left", which can move colour edges by half a pixel. Most people cannot see it.`
  - If the two statements conflict: `The MKV wrapper says "top-left" but the video itself says "left". MP4 keeps only the video's own "left".`
- **Language**
  - `[Cosmetic] Regional language: English (United Kingdom), en-GB`
  - `Not kept. It becomes plain English (en). Players that choose a track by region treat it as plain English.`
- **Tags**
  - `Whole file`
  - `[Cosmetic] Tag "comment": "Disc 2, director's cut"`
  - `Not kept. Library apps will not show it. You can type it back in on the Metadata tab.`
- **Reel name**
  - `Time code track 6`
  - `[Cannot be recovered] Reel name: A001C003`
  - `Not kept in MP4. Editing apps that find the original footage by reel name will not find it. MOV keeps it.`
- **Picture subtitles**
  - `Subtitle track 5 · English · picture subtitles (PGS)`
  - `[Affects playback or quality] Subtitle track`
  - `Not kept in this copy. Players will not offer these subtitles.`
- **Subtitle styling**
  - `[Affects playback or quality] Styling of MP4 text subtitles`
  - `Not kept. Fonts, sizes, colours and positions are lost; the text, timing, bold, italic and underline are kept.`
- **Recording details**
  - `[Cannot be recovered] Recording place: +51.5074-000.1278/`
  - `Not kept. Photos and maps will not know where it was filmed. Only the original keeps it.`

### 1.4 Dialog wireframe

Built as an `NSAlert` with a SwiftUI accessory view, used by Remuxing (`approveDetailLoss`), by Joining (replacing `approveLeftOut`), and by the Queue's stopped-job review.

```
┌─ Some details cannot be kept ──────────────────────────────────────┐
│ "Trailer.mkv" saved as MP4 would not keep 3 details.                │
│ Your original file is not changed.                                  │
│ [only if the job also moves or replaces the original:]              │
│ This job then moves the original to the Trash, so the Trash would   │
│ hold the only copy of these details.                                │
│ ┌ (scrolling list, about 8 rows visible, grouped by file then track)┐│
│ │ Trailer.mkv → MP4   (file headings appear only when 2+ files)    ││
│ │ Whole file                                                       ││
│ │  ⛔ Cannot be recovered   Recording place: +51.5074-000.1278/     ││
│ │     Not kept. Photos and maps will not know where it was filmed. ││
│ │ Video track 1 · HEVC 3840×2160 · HDR10                           ││
│ │  ⚠ Affects playback or quality   Colour sample position: top-left││
│ │     Not kept. Players will assume "left" …                       ││
│ │ Audio track 2 · English · Dolby TrueHD 7.1 (Atmos)               ││
│ │  Aa Cosmetic   Name: "English (Dolby TrueHD with Dolby Atmos)"   ││
│ │     Not kept. Players will show their own label …                ││
│ └──────────────────────────────────────────────────────────────────┘│
│ 1 cannot be recovered · 1 affects playback or quality · 1 cosmetic  │
│                                                   [Copy List]       │
│ MOV keeps all of them.        (shown when every file can switch)    │
│ ☐ Don't ask again when only cosmetic details would be lost          │
│   (suppression checkbox: shown only when every row is Cosmetic and  │
│    the job neither replaces nor trashes the original)               │
│                    [Cancel] [Use MOV Instead] [Continue Without Them]│
└─────────────────────────────────────────────────────────────────────┘
```

- **Buttons:** no default button; Escape cancels.
- **Joining:** buttons are [Continue Without Them] and [Cancel]. The switch line reads "MKV keeps all of them. To use it, cancel, choose MKV and join again." The informative text says "The joined MP4 would not keep N details. Your clips are not changed."
- **Queue stopped-job review:**
  - Title: "A detail was not on the agreed list".
  - Text: "'Trailer.mkv' as MP4 stopped after the copy: the check found 1 detail that was not shown before. Nothing was saved, and your original file is not changed."
  - Accessory view: the same list, plus [Copy List] and [Open Run Log].
  - Buttons: [Run Again Without Them] (puts the job back at the front of the queue with these items added to its approval) and [Close].
- **Open Run Log** appears only in this stopped-job review. Before a run there is no log yet; Copy List covers that case.
- **Remembered choice:**
  - Setting: Settings › Remuxing, "When only cosmetic details would be lost: Ask every time (default) / Continue and list them in the Run Log". Key `cosmeticLossChoice`, default `ask`.
  - It never applies to functional losses, nor when the job moves or replaces the original.
  - The file row still shows the warning line, and the run log says the items were "agreed by your setting".
- **File row warning line:** e.g. `⚠ MP4 cannot keep 1 detail (affects playback or quality). Review…`. Review… opens the list read-only, with an OK button.
- **Pending-job summary** adds `Agreed: N details not kept`.

Run log block, written at job start, with the `text` of each item:

```
Details this copy will not keep, agreed before it started (3):
- Video track 1 · HEVC 3840×2160 · HDR10 — Colour sample position (chroma location): top-left. Players will assume "left", which can move colour edges by half a pixel. [Affects playback or quality]
…
```

After the check, one of:
- `Checked after the copy: the new file is missing only the details agreed above.`
- the existing `Not kept, as agreed: …` lines, which carry the measured values.

### 1.5 VoiceOver

- The list's accessibility label is "Details that cannot be kept, 3 items".
- Each row is one combined element, read in this order: track, severity word, detail, value, effect. Example: "Audio track 2, English, Dolby TrueHD 7.1. Cosmetic. Name, English (Dolby TrueHD with Dolby Atmos). Not kept. Players will show English 7.1."
- Severity is always a word plus a symbol, never colour alone.
- Copy List and Open Run Log have explicit labels.
- The alert's informative text carries the summary, so it is read first.

### 1.6 Chroma location write-back (D-114)

For MP4 and MOV remuxes, when the HEVC or H.264 video states no chroma location and the MKV wrapper states a value other than "left":
- add `hevc_metadata` or `h264_metadata` with `chroma_sample_loc_type` to the video's filter chain (after any existing filters);
- verify three things:
  1. the decoded-picture hash equals the source's;
  2. the location reads back as the wrapper's value;
  3. the parameter sets equal the source's sets passed through the same filter, which needs an allowance in the unit check.

Never overwrite a value the video states itself; that case stays a loss row. Joins: tracker issue.

---

## PIECE 2: audio companions (#219, the owner's decision, not reopened)

### 2.1 Capability table

All verified here except where marked.

| Source layout | MKV output | MP4 output | MOV output |
|---|---|---|---|
| stereo, 5.1 | as today (ALAC and/or FLAC as chosen) | as today | as today (ALAC) |
| 5.1(side) | unchanged: ALAC needs a speaker-label change, so the queue skips it (existing gap, separate issue) | same | same |
| 7.1 (ALAC cannot hold it), default setting | FLAC 7.1 exact, then ALAC 7.1 wide | FLAC 7.1 exact, then ALAC 7.1 wide | ALAC 7.1 wide only (MOV cannot hold FLAC) |
| 7.1(wide) source (from the code) | ALAC direct, no relabel | same | same |
| other 8-channel layouts, or more than 8 channels | FLAC only if 8 or fewer channels; ALAC skipped: "ALAC has no layout for these speakers" | same | nothing, with the reason |

### 2.2 Where the plan is made (builder instructions)

- **`companion_parameters(track, codec, layouts, speaker_fallback=None)`:**
  - For ALAC with a `7.1` source and a fallback that allows the wide layout, return target layout `7.1(wide)` with the channelmap filter above.
  - `changes` reads: "Speaker labels: 7.1 → 7.1 wide. Every channel is kept; side surrounds play from the front on Apple players."
  - The fallback "5.1 ALAC downmix" returns today's downmix target.
  - Never set `apple_encoder` (afconvert) when channels > 6.
- **`queued_lossless_companions`:** accept a change only when it is exactly the one the fallback setting authorises (wide relabel or downmix). Pass those targets as approved changes so `remux()` accepts them. Any other change is skipped as today.
- **`remux()`:** add a `speaker_fallback` parameter. Change the loop order to `('aac', 'flac', 'alac')` so FLAC comes before ALAC. `sort_planned_audio` is a stable sort, so FLAC then ALAC stay together after the original.
- **`run_native_job`:**
  - `allowed_codecs`: `{'alac', 'flac'}` for MKV and MP4, `{'alac'}` for MOV.
  - New job field `speaker_fallback`; when it is absent, use the default.
- **Swift:** `losslessCodecs` allows FLAC for MKV and MP4.
- **Dedupe:** never two companions of the same codec from one track. No FLAC companion of a FLAC track.
- **Auro-3D:** a protected track never gets a relabelled ALAC; it can still get the exact FLAC. Add "same layout" to `auro_copy_blocker`. This is applied from D-012/D-069 ("when unsure change nothing"): relabelled channel positions might break Auro-3D (unverified).
- **Track order and default flag:** a companion sits right after its original, with the `default` flag 0. The default track is chosen only among originals (`default_audio_index`, from the code). Test that a companion never becomes the default track or moves the original.
- **Companion titles:**
  - FLAC: `English · FLAC 7.1`.
  - ALAC wide: `English · ALAC 7.1 wide (side surrounds play from the front on Apple players)`.
  - Atmos source: insert ` · Atmos bed, no Atmos` after the format. Detect Atmos from the profile or title; `is_spatial_audio` already reads both.
  - My extension, not the owner's wording: DTS:X gets "DTS:X bed, no DTS:X".
  - The Auro-3D label and the auto-rename keep these notes, as they do today for `AURO_LABEL`.
- **Run log names the encoder:** e.g. "Track 2 → ALAC companion, 7.1 wide, 48 kHz, 24-bit. Encoder: FFmpeg ALAC. Decoded samples match the source through the same relabelling."
- **Inspection:** `queue_inspection` returns `companionPlans: {format: {"alac": {fallback: [outcome]}, "flac": [outcome]}}` for MKV, MP4 and MOV. Each outcome is `{track, source, adds: [{codec, layout, title, encoder, upToBytes}], skipped: [{codec, reason}]}`. That is what `LOG.info` throws away today. Swift only renders these outcomes; it does not recompute them.
- **Space (no remux space check exists today, from the code):**
  - Upper bound per companion = duration × sample rate × channels × bit depth / 8.
  - Show "up to N GB" in Edit Options.
  - At job start, refuse before writing if free space is less than source size + companions + 5%. Message: "Not enough free space beside the destination: about 72 GB is needed (the copy plus up to 9.8 GB of lossless sound); 60 GB is free."
- **Setting:** Settings › Audio, "When ALAC cannot hold the speakers". Key `alacSpeakerFallback`.
  - `flac-and-alac-wide`: "FLAC with the same speakers, and ALAC 7.1 wide (Recommended)"
  - `flac`: "FLAC only"
  - `alac-wide`: "ALAC 7.1 wide only"
  - `alac-downmix`: "ALAC mixed down to 5.1"
  - `skip`: "Skip the lossless copy"
  - Per-file override in Edit Options: "Use setting (…)".
  - MOV with "FLAC only" gives no companion and the reason: "MOV cannot hold FLAC. Choose MP4 or MKV, or change the setting."
- **Before running:**
  - File row: `Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide`, or `No lossless copy for track 2 (see Edit Options)`.
  - Edit Options › Audio lists each lossless track with its outcome, its size, and the reason for anything skipped.

### 2.3 The owner's example, end to end

Source: HEVC HDR10, TrueHD Atmos 7.1, E-AC-3 Atmos 7.1 (default), AC-3 5.1(side). Output MP4 with AAC and ALAC on.

- **File row:** `MP4 · HDR10 · DV 8.1 from HDR10 · AAC if needed · Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide · Tags and sidecars`. No loss line: the titles are kept, and the wrapper-only chroma location is written back (D-114).
- **Output tracks:**
  1. Video
  2. TrueHD 7.1 (original)
  3. `English · FLAC 7.1 · Atmos bed, no Atmos`
  4. `English · ALAC 7.1 wide · Atmos bed, no Atmos (side surrounds play from the front on Apple players)`
  5. E-AC-3 7.1, still the default
  6. AC-3 5.1
  7. AAC 5.1 made from track 4, as in the owner's log
- **Run log:** names both encoders and the sample checks.
- **MOV:** not offered for this file, because MOV cannot hold TrueHD. A PCM 7.1 source going to MOV gets ALAC 7.1 wide only.

### 2.4 Tests

- Generated 24-bit 7.1 with a distinct signal per channel.
- Decoded samples equal through the same map for ALAC, and exactly equal for FLAC.
- Layout round trip in FFmpeg and in Apple's reader, using the `AudioReadCheck` from the earlier alac-companion scratch folder.
- No downmix unless the setting says so.
- `afconvert` and `alac_at` never used for more than 6 channels (a 32-bit 7.1 source).
- Never a bare `-c:a alac` on 8 channels.
- FLAC before ALAC; the companion never default; the original default unchanged.
- Inspection JSON `companionPlans` for MKV, MP4 and MOV sources.
- 5.1 and stereo unchanged.
- The Auro-3D-protected 7.1 case: FLAC only.
- The space refusal.

### 2.5 Decision record text, D-109 "Audio companions keep the speakers, or say why"

- **Date:** 2026-12-02. **Status:** in force.
- **Question:** what should happen when an ALAC companion cannot keep a track's speakers (for example an ordinary 7.1 mix, because ALAC's only 8-channel layout is "7.1 wide")? (#219)
- **Answer (the owner):**
  - For MKV and MP4 outputs, add a FLAC companion with exactly the source's speakers and, immediately after it, an 8-channel ALAC companion marked 7.1 wide. FFmpeg makes it (channelmap to 7.1(wide), then alac), and it is checked by decoded-sample hash through the same map.
  - For MOV, add only the ALAC 7.1-wide companion.
  - Never use `afconvert` or `alac_at` for more than 6 channels; they drop the rear pair.
  - Never downmix unless the user chooses it.
  - Show the outcome on the file row and in Edit Options before running, and name the encoder in the run log.
  - Label ALAC-wide companions plainly in the track name, and label companions of Atmos tracks "Atmos bed, no Atmos".
  - A setting "When ALAC cannot hold the speakers" offers: the above (default), FLAC only, ALAC 7.1 wide only, ALAC 5.1 downmix, Skip.
- **Rules out:** silent downmixes; Apple encoders for more than 6 channels; a companion becoming the default track.
- **Where:** `companion_parameters`, `queued_lossless_companions`, `remux`, `run_native_job`, `queue_inspection` in `src/engine/remux_helper.py`; `QueueOptions` and the Settings Audio tab in `src/apple/MacRemuxHelperApp.swift`.
- **Supersedes:** nothing (it applies D-016 to companions).
- **Issue:** #219.

---

## PIECE 3: settings on the main window (owner's request)

### 3.1 Inventory and placement

Disabled text appears beside or under the control. The batch version says "no listed file has …"; the per-file version says "this file has no …". Nothing is silently hidden.

**Output group:**
- **Format.** Always shown; only usable formats are offered, as today.
- **Replace same-format originals (old file to Trash).** Applies when the file is already in the chosen format. Default on (unchanged). Disabled: "Not available: no listed file is already MP4."
- **Move source to Trash after export.** Default from Settings.
- **Channels (programmes).** Per file only; when a recording holds 2 or more channels.

**Video group:**
- **Rename video tracks.** Applies when the file has video. Default from Settings (off).
- **Add DV 8.1 from HDR10+, Add DV 8.1 from HDR10, Remove Dolby Vision, Remove HDR10+.** Each applies on its `hdr-*` capability; default off. Disabled text uses the worker's reason, e.g. "Not available: no listed file has Dolby Vision."
- **Picture shape stated in MKV.** Applies when the file has 2 or more shapes and the output is MKV. Default from Settings. Disabled: "Not needed: no listed recording changes picture shape" / "Only for MKV: MP4 and MOV keep every shape."

**Audio group:**
- **Rename audio tracks.**
- **Add AAC companions when needed.** Applies when there is a non-AAC sound track. Default on. Disabled: "Not available: no listed file has sound other than AAC."
- **Allow small AAC changes.** Applies when AAC is on.
- **Add ALAC companions.** Applies on `companion-alac`. Default off. Disabled: "Not available: no listed file has lossless sound (Dolby TrueHD, DTS-HD Master Audio, FLAC or PCM)."
- **Add FLAC companions.** Applies on MKV or MP4 with `companion-flac`. Disabled: "Not available in MOV: MOV cannot hold FLAC."
- **When ALAC cannot hold the speakers.** Applies when ALAC is on and a track does not fit ALAC (new fact). Disabled: "Not needed: ALAC holds the speakers of every listed lossless track."
- **ALAC source per language.** Moves from the file row into Edit Options.

**Subtitles and captions group:**
- **Keep subtitles and captions.** Default from Settings.
- **Rename subtitle and caption tracks.**
- **CEA-608 / CEA-708.** Existing reasons.
- **Information line:** "Picture subtitles go to MP4 and MOV as sidecar files, with draft text for review." Shown when the file has picture subtitles; this already happens automatically.

**Tags and sidecars group:**
- **Save tagged media and sidecars**, with **Catalog lookup**, **Artwork** and **Jellyfin trickplay** under it.
- **Keep data a copy cannot hold in a file beside it.** Moved here from Settings, with Settings still holding the default. New fact `data-tracks`. Disabled: "Not needed: no listed file has teletext, ad markers or other data tracks."

**Joining tab:**
- **Exact starts** for the chosen output format. It is the same stored setting as in Settings. Disabled: "Not needed: no clip starts part-way through."

**Stay in Settings** (preferences, not file facts): AAC encoder and quality; Protect tracks that can't be checked; the defaults for titles, subtitles, Trash, picture shape, data sidecar and exact starts; the two new settings; Catalogs; Credits.

**Stay in "Advanced Remux…"** (renamed from "Advanced…"), because they choose files or need step-by-step review:
- reviewed SRT or ASS files, OCR cue positions, crop margins;
- LRC lyrics;
- attaching caption files;
- ALAC replacement;
- typed track order;
- title-only edit in place and "Update Existing File";
- Tag and Package; presets.

**Replaced by automatic behaviour already in queued jobs:** the timed-text conversion prompt, the bitmap sidecar prompt, the per-track AAC/ALAC/FLAC prompts, and the output container and destination prompts.

**Second wave (needs new job fields):**
- Dolby Pro Logic II stereo copies (per track, in Edit Options; applies to tracks that can be matrixed);
- AAC downmix approval (per track; default off);
- MKV SRT copies of styled subtitles.

### 3.2 Remuxing tab wireframe

```
[Add Files…] [Clear Input Files]           [Advanced Remux…] [Set Up Tools…] [Open Logs]
Input Files · 3
┌ Trailer.mkv                    (Batch Defaults)   [Edit Options…] [Queue File] [×]
│ MP4 · HDR10 · AAC if needed · Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide · Tags and sidecars
│ ⚠ MP4 cannot keep 1 detail (affects playback or quality). Review…
│ Auro-3D not checked (protected)
└
Batch Defaults · 2 of 3 files use these
 Format [MP4|MKV|MOV|WEBM|M4A…]   After export: ☑ Replace same-format originals ☐ Move source to Trash
 ▸ Video — DV 8.1 from HDR10                                   (applies to 2 files)
 ▾ Audio — AAC if needed · ALAC; 7.1 → FLAC + ALAC 7.1 wide
     ☑ Add AAC companions when needed
         ☑ Allow small AAC changes (sample rate, precision, speaker labels)
     ☑ Add ALAC companions
     ☐ Add FLAC companions          Not available in MOV: MOV cannot hold FLAC.
     When ALAC cannot hold the speakers: [FLAC and ALAC 7.1 wide (Recommended) ▾]
         Applies to 1 file: Trailer.mkv, track 2 (7.1).
 ▸ Subtitles and captions — Keep · CEA-608
 ▸ Tags and sidecars — Tagged media · Catalog lookup · Trickplay
New Job Destination …   [Remux Now] [Queue Ready Files] [Run Queue]
```

- **Edit Options…** uses the same groups with this file's facts, plus Detected Tracks, Channels, ALAC sources, per-track HDR and the per-file speaker fallback. Buttons stay as they are: [Use Batch Defaults] [Cancel] [Save for This File].
- **Collapsed group headers** show a one-line summary of what is switched on.
- **Expanded/collapsed state** is remembered with `@AppStorage`, wrapped in try-style defaults.
- **Keyboard and VoiceOver:**
  - Disclosure headers are focusable; Space toggles them.
  - Each header's accessibility label includes its summary.
  - A disabled control carries its reason in a visible caption, in `.help`, and in `.accessibilityHint`.
  - Tab order: Format, then the groups in order.

### 3.3 Joining tab wireframe

```
(clip list, unchanged)
Start and end by [Time|Frame]                         [Preview and Trim…] [Use Again]
Output [MKV|MP4|MOV]   Exact starts: [Automatic (Recommended) ▾]   [Join Clips…]
                       Not needed: no clip starts part-way through.
Save to … · free space                                [Choose Folder…]
```

The join check's losses appear in the shared loss dialog.

### 3.4 Migration

- **All existing keys keep their values:** `renameVideoTitles`, `renameAudioTitles`, `renameSubtitleTitles`, `keepSubtitlesByDefault`, `createCEA608ByDefault`, `createCEA708ByDefault`, `preferredAACEncoder`, `fdkAACVBRMode`, `protectUncheckedAuroTracks`, `trashSourceAfterExportByDefault`, `keepDataSidecar`, the picture-shape key, the StartChoice keys, and the Advanced preset file.
- **New keys:** `alacSpeakerFallback` (default `flac-and-alac-wide`), `cosmeticLossChoice` (default `ask`), and the group-expansion keys.
- **`QueueOptions` gains:** `dataSidecar` (starting from the setting), `speakerFallback: String?`, and later `matrixTracks` and `aacDownmix`.
- **`RemuxJob` gains:** `speaker_fallback` and `accept_losses`. The worker accepts missing fields with safe defaults.

### 3.5 Guide (USER_GUIDE.md and the in-app guide; only ##, ###, paragraphs and single-level lists)

- **Remuxing:** rewrite around the groups, with `### Video`, `### Audio`, `### Lossless copies of 7.1 sound`, `### Subtitles and captions`, `### Tags and sidecars`, `### Originals`, `### Details a format cannot keep` (the three severities, Copy List, the remembered choice), `### Advanced Remux`.
- **Joining:** add `### Details a join cannot keep` and an Exact starts pointer.
- **Queue:** the stopped-job Review.
- **Names and track flags:** say titles are kept in MP4 and MOV.
- **Settings:** list the two new settings.
- **Fix the stale lines from #218 minor point 2:** README around line 188 and USER_GUIDE around line 410.

---

## Builder packages

Builders are Sonnet at Medium effort unless noted.

| Package | Files | Depends on | Risk | Opus review |
|---|---|---|---|---|
| P1-A loss items in the worker (model, severity, exact predictions, remove `INVENTORY_CLASS` from remuxes, log block, `MEEDYA_UNAGREED_LOSSES`, join `losses`, approval by ids, join advice, `name_losses` accepts `name`) | new `src/engine/loss_items.py`, `src/engine/remux_helper.py`, `src/engine/inventory.py`, tests | none | high | yes, together with P1-C |
| P2-A companions in the worker | `src/engine/remux_helper.py`, tests | after P1-A (same file) | high | yes, together with P2-B |
| P3-B inspection facts (`data-tracks`, `alac-cannot-hold`, picture subtitles and others) | `src/engine/remux_helper.py` | after P2-A | low | with P3-A |
| P3-A main-window groups, disabled reasons, Exact starts on Joining, ALAC pickers into Edit Options, rename to Advanced Remux | `src/apple/MacRemuxHelperApp.swift` | P3-B | medium | yes |
| P2-B Swift companions (setting, override, row outcome, FLAC for MP4, job field) | Swift | P3-A, P2-A | medium | with P2-A |
| P1-C loss dialog, row warning, queue review, remembered choice | Swift | P1-A, P3-A | medium | with P1-A |
| P1-B chroma location write-back, with a DV 8.1 test | `src/engine/remux_helper.py`, tests | P1-A | high | yes, on its own |
| P3-C second wave (Pro Logic II, AAC downmix, MKV SRT copies in the queue) | both | P3-A | medium | yes |
| P-DOC guide, README, decision records D-109 and D-113 to D-115 and the index | docs | each piece | low (Haiku) | no |

Constraints:
- **Ship together in one build:** P1-A with P1-C, and P2-A with P2-B. Each pair changes the JSON contract between app and worker.
- **Sequencing:** the worker packages all edit `remux_helper.py`, so they must run one after another. Same for the Swift packages and `MacRemuxHelperApp.swift`.

Decision records to write:
- **D-113:** every detail is listed with its value, effect and severity, and what is shown is exactly what is approved. It ends the class approval from #177 for remuxes and partly supersedes D-102's wording. Applied from #217 and the owner's principles.
- **D-114:** MP4 and MOV keep track names, so they are not listed. A chroma location stated only by the MKV wrapper is written into the video's own setup data, verified by the decoded pictures. Applied from D-046 and D-080.
- **D-115:** settings that act on a file's contents move to the main window, enabled by what the file holds. The owner's request.
- **D-109:** the text in 2.5.

## Tracker issues

Update:
- #217: point to this design, the packages and D-113/D-114.
- #218: the join check now names predicted losses; minor point 1 covered.
- #219: D-109 and P2.
- #176: prediction covered; SEI comparison of joins still open.

Create:
1. Chroma location stated only by MKV written into the HEVC/H.264 setup data (P1-B, D-114).
2. Joins: write regional languages, chroma location and titles back in MP4/MOV joins (and verify titles).
3. A queued job stopped for an unagreed detail can be reviewed and run again (P1-C).
4. Queued ALAC companions are skipped for 5.1(side) sources because a speaker-label-only change counts as a change.
5. Do QuickTime Player and the TV app show MP4 and MOV track names? (manual check on the owner's Mac)
6. Remux free-space check before starting, including lossless companions (P2-A).
7. Settings grouped on the main window, enabled by file contents (P3-A/B, D-115).
8. Second wave: Pro Logic II copies, AAC downmix approval and MKV SRT copies in queued jobs (P3-C).
9. Joining: check clips (and show losses) before choosing a file name (enhancement, later).

## Questions for the owner

None. The open points are settled by:
- the owner's D-109 answer;
- D-046/D-080 (write details back where the format can hold them), which covers the chroma write-back;
- D-102 and #217's own request ("what is shown is exactly what is approved"), which covers stopping on unshown losses;
- the principles: never lose the only good copy; when unsure, change nothing.

The Auro-3D guard on relabelled ALAC and the "DTS:X bed" label are applied from those principles and listed here for visibility.
