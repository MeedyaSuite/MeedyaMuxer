# Plan: our own grouped Properties view (issue #349)

**Closed:** published (D-190 to D-195).

Written 6 December 2026 by Opus (planning only; nothing in the repository was changed). Read against `origin/main`
at `a6f2cfd` (build 71 source plus the merge of #329), with the branches `fix/settings-layout` / `fix/main-window-layout`
(`1bbc783`, D-180) looked at for the layout conventions. Owner requests of 6 December 2026: "devise our own view of the
properties using a combination of our own analysis and MediaInfo/ffprobe ... to better group similar sections
together", and "feel free to further tweak/enhance the Properties tab and the displayed info".

---

## 0. What exists today (measured, not assumed)

**The tab** (`src/apple/MacRemuxHelperApp.swift`, `propertiesPane`, `inspectProperties`, `analyseProperties`,
`MediaInfoDetail`, `ReportView`): toolbar Choose File..., a Standard / Full switch, Switch File (history of 20);
Find, Save Report..., Copy Report; "Measure whole file" check boxes (Bit rates, timing and Dolby settings - on by
default; Loudness and peaks; Picture check), Stop / Measure Again; file name; progress line ("Checking the picture...
79%"); then ONE monospaced `NSTextView` holding the bundled MediaInfo's text report followed by the text blocks of
`src/engine/media_analysis.py` (WHOLE-FILE SCAN, LOUDNESS AND PEAKS, PICTURE CHECK). The owner's screenshot (build 71) shows
exactly that: MediaInfo blocks (Text #1, Text #2...) then the scan as a flat wall with aligned colons.

- MediaInfo is run by the app itself (`Contents/MacOS/mediainfo`, MediaInfoLib 26.10), text output, `--Full` for
  Full. Switching Standard/Full **re-runs MediaInfo**. No time limit; stdout read to the end in memory.
- The whole-file measurements run `media_analysis.py` (system `/usr/bin/python3`, 3.9.6) which prints
  `MEEDYA_ANALYSIS_STATUS=` and `MEEDYA_ANALYSIS=<json string of text>` lines. Text only; no structured data.
- FFprobe is used only inside `media_analysis.py` (its own `probe()`); its findings never reach the screen except as
  the scan's track titles.
- Our own analysis that the Remuxing tab already has (`remux_helper.py`): `probe()` (FFprobe plus QuickTime
  characteristics: audio description, SDH, forced, original, dub), `analyze_movie_hdr` / `hdr_metadata`
  (HDR10, HDR10+, HLG, Dolby Vision profile/level/compatibility, from sampled frames), `is_spatial_audio`,
  `is_lossless_source`, `iamf_track_indices`, `needs_whole_copy` (Apple spatial/immersive video), Auro-3D detection
  (`auro_detect.py`, decodes parts), `embedded_caption_capability` (CEA-608/708, 6-second windows, 20 s limit),
  `recording_details` (camera, place, date), `chapter_files.read_document` (editions, nested chapters, languages,
  MP4 chapter track and pictures), `language_tags` (BCP 47 names, D-123), `queue_inspection` (what each output
  format would refuse or leave out, `loss_items`). **None of it is shown on Properties.**
- Decisions in force that bind this work: D-020 (whole-file measurements, decode stages off until ticked), D-021
  (an added file reaches Properties), D-039 (in-app help for every function), D-092 (parsers fuzzed, plain error),
  D-123 (language tags), D-136 / D-139 (resizable, remembered sizes; `PaneSplit` with `PaneRule`, sizes remembered as
  `paneSize.<name>`, double-click resets, VoiceOver-adjustable dividers), D-146 (honest progress), D-150 (bounded
  worker output), D-180 (on its branch: sidebar of sections, pages that scroll, short notes with detail behind an
  information button). Open issues: #349 (this), #50, #52 (read the file fewer times), #53, #54, #232, #344 (neutral
  format badges, no third-party logos).

**Sample files** (generated only, in the session scratch folder `samples/`): `sample.mkv` (HEVC Main 10 with HDR10
x265 SEI, E-AC-3 5.1 English "Main 5.1", AAC French commentary, FLAC English, SRT English forced, ASS French, three
chapters, a PNG cover attachment); `lang.mkv` (same, with `language-ietf=en-GB`, original and hearing-impaired flags
set by `mkvpropedit`); `sample.mp4` (HEVC `hvc1` HLG, AAC English, E-AC-3 5.1 German, `tx3g` subtitles, chapters,
title tag); `big.mkv` (526 MB, `-c copy` loop). Both tools were run on each (MediaInfo text, JSON, JSON `--Full`;
FFprobe with the worker's own options).

**What each source reported for the same file (findings that shape the rules):**

| Fact | FFprobe | MediaInfo | Our analysis | Consequence |
|---|---|---|---|---|
| HDR10 static metadata in MKV (from x265 SEI) | **absent** (stream level, no frames) | Mastering display P3, 0.0001-1000 cd/m2, MaxCLL 1000, MaxFALL 400, "SMPTE ST 2086, HDR10 compatible" | `HDR10` (sampled frames) | HDR: ours, then MediaInfo, then FFprobe |
| Language of a track with `language-ietf=en-GB` | `eng` (old code only) | `en-GB` | `language_tags` names it | Language: ours (Matroska IETF / MP4 `elng`), then MediaInfo, then FFprobe |
| ASS subtitle language | `fre` (bibliographic code) | `fr` / "French" | | Normalise codes before comparing |
| E-AC-3 bit depth | none | "32 bits" (decoder output, not stored) | | Hide bit depth for lossy audio; keep it in raw |
| Channel layout | `5.1(side)` | `L R C LFE Ls Rs` | | Show both together, compare only the count |
| Stream durations in MKV | only in a `DURATION` tag | from the blocks | scan measures start/end | Prefer MediaInfo; scan is its own group |
| File duration | 12.021000 s | 12 s 21 ms | | Prefer FFprobe (finer) |
| Codec name / level / tier | `hevc`, `Main 10` | `Main 10@L3.1@Main`, "Dolby Digital Plus" | | MediaInfo for names, profile, level, tier |
| Dolby header settings | none | dialnorm -31 dB, bsid, acmod | scan: settings over time | MediaInfo states, scan measures |
| MP4 chapters | 3 chapters + a `data`/`bin_data` stream 4 | Menu #1 (the QuickTime chapter track, StreamOrder 4) **and** Menu #2 (Nero `chpl`) | chapter reader | Chapter text track goes to Chapters, not "data"; both lists named |
| FLAC | | MD5 of the unencoded audio | | MediaInfo-only fact, kept |
| Track matching | `index` 0-based | `StreamOrder` 0-based **equals FFprobe `index`** on every track; cover and Nero menu have none | | Join on StreamOrder = index; unmatched MediaInfo entries kept in their own group |
| Extradata hash | SHA-256 per stream | none | | FFprobe-only, Everything level |
| Flags | dispositions incl. `original`, `comment`, `hearing_impaired` | Service kind `O / C`, `HI`, `CM` | QuickTime characteristics | Union, cross-checked |

**Timing on the 526 MB MKV:** MediaInfo JSON 0.04 s, MediaInfo `--Full` 0.04 s, FFprobe header read 0.02 s, packet
listing (what the scan reads) 0.55 s; importing the worker 0.28 s. Header reads are cheap; whole-file passes are the
only slow part and they stay opt-in as D-020 says.

---

## 1. The normalised property model (schema 1)

One JSON document per file, produced by the worker, decoded by Swift, exported as-is. Every value carries where it
came from.

```
Model {
  schema: 1
  file:     { path, name, size, modified, device, inode, readAt }
  sources:  [ Source ]            // one per source, always all four, even when not run
  summary:  { line: String, badges: [Badge] }
  notices:  [ Notice ]            // the health list at the top
  sections: [ Section ]           // in display order
  raw:      { mediainfoText, mediainfoFullText, mediainfoJSON, ffprobeJSON, scanText: [String] }  // kept, capped
}
Source  { id: "ours"|"mediainfo"|"ffprobe"|"scan", name, version, state: "done"|"failed"|"timedOut"|"notRun"|"missing"|"running",
          seconds, message }
Section { id ("file", "stream:<ffprobe index>", "chapters", "attachments", "tags", "sources"),
          kind: file|video|audio|subtitle|picture|attachment|data|chapters|tags|sources,
          title ("Audio 1 - English - E-AC-3 5.1 - Main 5.1"), streamIndex?, trackId?, badges: [Badge], groups: [Group] }
Group   { id, title, level: "key"|"standard"|"everything", facts: [Fact], rows?: [[String]] (tables, e.g. chapters) }
Fact    { id ("audio.channels"), label, value (friendly), exact? (e.g. "4,350,186 bytes"), level,
          sources: [SourceId], chosen: SourceId,
          differs?: { values: [{source, value}], rule: String, note: String } }
Badge   { id, text ("HDR10"), kind, explain (one plain sentence), sources }
Notice  { id, severity: "info"|"worth knowing"|"problem", text, about?: sectionId, sources, affects?: [ "remux.MP4", ... ] }
```

**Units, always friendly first with the exact value beside it:** sizes in Finder's decimal units with bytes
("4.35 MB (4,350,186 bytes)"); durations as clock plus seconds ("0:00:12.021 (12.021 s)"); rates in kb/s or Mb/s
with the exact bit/s at Everything; frame rate as decimal plus fraction ("23.976 fps (24000/1001)"); sample rate
"48 kHz"; light "1,000 cd/m2". The raw views keep each tool's own wording (MediaInfo's MiB stays MiB there).

**Which source wins (the rules, in one table in `src/engine/properties_model.py`, `PREFERENCE`):**

| Fact family | Order | Why (measured above unless said) |
|---|---|---|
| Container name, brand, version, writing app | MediaInfo, FFprobe | FFprobe's format name is a list (`mov,mp4,m4a,...`); brands from FFprobe tags |
| File duration, overall bit rate, size | FFprobe, MediaInfo | finer figures; size from the file system first |
| Stream duration | MediaInfo, FFprobe | FFprobe has only a tag in MKV |
| Codec, commercial name, profile, level, tier | MediaInfo, FFprobe | MediaInfo gives level and tier; FFprobe codec name kept as the identity key |
| Width, height, display aspect, pixel aspect, crop | FFprobe, MediaInfo | from the stream's own setup; both shown when they differ (D-049 / D-144 territory) |
| Colour range, primaries, transfer, matrix, chroma location | FFprobe, MediaInfo | identical names after normalising; D-083 (unspecified range = limited) noted |
| HDR format, mastering display, MaxCLL/MaxFALL, Dolby Vision, HDR10+ | ours, MediaInfo, FFprobe | FFprobe misses SEI-only HDR10 in MKV |
| Spatial or immersive audio (Atmos, DTS:X, APAC, IAMF, MPEG-H, ambisonics, Auro-3D) | ours and MediaInfo together (a "yes" from either shows, with its source) | MediaInfo reads JOC / XLL X from the bitstream; ours finds APAC, IAMF, Auro-3D |
| Channels and layout | count: FFprobe, MediaInfo; layout: both shown together | different vocabularies |
| Bit depth | lossless and PCM: FFprobe `bits_per_raw_sample`, MediaInfo; lossy: not shown | MediaInfo's "32 bits" for E-AC-3 |
| Language | ours (Matroska `LanguageIETF`, MP4 `elng`), MediaInfo, FFprobe | FFprobe shows `eng` for `en-GB` |
| Track name, flags (default, forced, SDH, commentary, original, dub, audio description) | ours (probe with QuickTime characteristics, mkvmerge), FFprobe, MediaInfo | union; any disagreement shown |
| Chapters | ours (chapter reader: editions, nested, languages, pictures), MediaInfo, FFprobe | MP4 has two lists; FFprobe shows one |
| Anything only one source states | that source | never dropped |

**Comparing:** values are normalised before comparing (language codes to BCP 47, colour tokens to one vocabulary,
numbers within a tolerance: durations 0.05 s, bit rates 1 %, frame rates 0.001). Equal values merge into one fact
listing every source that agreed. **Different values are never hidden:** the preferred value is shown, a small
"differs" mark sits beside it, and the mark opens a popover listing each source's value, the rule that chose, and a
plain note ("FFprobe shows only the old three-letter code"). The JSON export always carries all values.

**MediaInfo facts not in the catalogue** go into "Other details from MediaInfo" in the same section (Everything
level), and FFprobe's leftovers into "Other details from FFprobe", so the grouped view at Everything holds everything
the raw outputs hold. MediaInfo entries with no `StreamOrder` (cover in MKV, the Nero chapter list) are matched by
type and order, or go to Attachments / Chapters; if they still match nothing they get "Unmatched MediaInfo details".

**The whole-file measurements become part of the model** (coordinator note): each stage adds a group to the stream it
measured, with source `scan` shown as **"our scan"**:
- "Measured across the whole file" (bit rates 1 s and 10 s with where, stream size and share, start/end, pictures or
  packets, smallest/largest packet, measured frame rate, frame spacing, keyframes and spacing, timing gaps and
  overlaps; for subtitles events and time on screen; Dolby settings over time); on the File section, container
  overhead.
- "Loudness and peaks" (integrated, range, true peak, silences) and "Picture check" (frame types, interlacing,
  decoding messages, brightest point estimate) as their own groups.
- Cross-checks between stated and measured values become notices, e.g. stated constant frame rate but measured
  variable; stated and measured duration differ by more than 1 s; timing gaps found; longest keyframe spacing over
  10 s (slow seeking); true peak at or above 0 dBFS (possible clipping); measured peak bit rate above a stated maximum.

---

## 2. Grouping, levels, search, copy and export

**Section order:** Summary and notices (always on top) - File - Video (each) - Audio (each) - Subtitles (each) -
Pictures and attachments - Data and timed metadata - Chapters - Tags - Sources.

**Groups per section, in order** (level in brackets: K = Key facts, S = Standard, E = Everything):

- **File:** Overview [K] (container, size, duration, overall bit rate, track counts, title) - Container details [S]
  (brand and compatible brands, version, web-optimised (MP4/MOV: index before the media), writing application and
  library, created and modified dates, unique ID) - Recording details [S] (camera, lens, place, recording date, from
  `recording_details`) - Structure [S] (programmes for TS, stream groups, Apple spatial/immersive video copy needed) -
  Measured across the whole file [S, our scan] - Other details from MediaInfo / FFprobe [E].
- **Video:** Overview [K] (format with commercial name, profile/level/tier, resolution, frame rate, scan type, HDR
  kind, stated bit rate, language, name, flags) - Picture shape [S] (stored size, display size, display aspect, pixel
  aspect, cropping, orientation, stereo or spatial video, projection) - Colour and HDR [S] (bit depth, chroma
  subsampling and location, range, primaries, transfer, matrix, HDR format, mastering display, MaxCLL/MaxFALL, Dolby
  Vision profile/level/compatibility/layers, HDR10+) - Captions inside the picture [S] (CEA-608/708) - Coding [S/E]
  (codec ID, frame rate mode, GOP and B-frames when stated, encoder; encoding settings and extradata hash at E) -
  Measured across the whole file [S, our scan] - Picture check [S, our scan] - Identity [E] (stream index, track ID,
  UID) - Other details [E].
- **Audio:** Overview [K] (format with commercial name, channels and layout, sample rate, language, name, role:
  default, commentary, original, dub, audio description) - Spatial and immersive [K when present] (Atmos, DTS:X,
  APAC, IAMF, MPEG-H, ambisonic order, Auro-3D: found / not found / not checked) - Coding [S] (lossless or lossy, bit
  depth when meaningful, stated bit rate and mode, samples per frame, codec ID, encoder, FLAC MD5) - Dolby settings
  [S] (dialogue level, bitstream mode, compression profiles from the header) - Measured across the whole file [S, our
  scan] - Loudness and peaks [S, our scan] - Identity [E] - Other details [E].
- **Subtitle:** Overview [K] (format, text or pictures, language, name, default, forced, SDH) - Content [S] (events,
  time on screen, picture size for PGS/VobSub, character set) - Measured [S, our scan] - Identity [E] - Other [E].
- **Pictures and attachments:** cover pictures [K] (type, format, size in pixels and bytes), attached files [S] (name,
  MIME type, description, size; fonts listed together).
- **Data and timed metadata:** each data track with a plain name: timecode, chapter names track (MP4), camera or
  location metadata, other; what it is and whether the app keeps it.
- **Chapters:** Overview [K] (lists/editions, chapter count, languages, nested yes/no, pictures yes/no) - one table per
  list [S] (start, name per language, length; nested shown indented); MP4 says which list players use (QuickTime
  chapter track) and which is the Nero list.
- **Tags:** file tags and per-track tags not shown elsewhere [S], each with its source.
- **Sources:** each tool, its version, state, time taken and any message [S] (always present, so a failure is never
  silent).

**Levels of detail** replace Standard / Full with a three-way switch **Key facts / Standard / Everything** (default
Standard, remembered under `properties.level`). The worker always fetches everything once; changing level only
filters and never reads the file again (today it re-runs MediaInfo).

**Collapsible groups:** every group is a disclosure group; open/closed state remembered per group id
(`properties.collapsed`), not per file. Expand All / Collapse All in a context menu and the View menu.

**Search and filter:** a search field above the content (Command-F when the grouped view is shown) filters facts by
label or value (case and accent insensitive), opens the groups that match, dims the rest of the sidebar and shows
"12 matches". A Show menu beside it: All / Only where sources differ / Only notices. Clearing the field restores the
previous open/closed state.

**Copy:** right-click a fact: Copy Value, Copy "Label: Value", Copy Every Source's Value. Right-click a section or
group header: Copy Section. **Copy Report** copies the whole report as grouped text at the current level and filter.

**Save Report...** offers a format choice in the save panel: **Text** (grouped, headings, aligned like MediaInfo's
text so it stays familiar; header with file, date, app version, level, source versions and states, notices) or
**JSON** (the full model, every source's value, schema number, plus the raw tool outputs). Raw tool outputs can also
be saved from the raw view (MediaInfo text, FFprobe JSON).

**Raw view kept:** a **View** switch: **Grouped / MediaInfo / FFprobe / Measurements**. MediaInfo shows its own text
(Standard text at Key facts/Standard, `--Full` text at Everything), FFprobe its JSON pretty-printed, Measurements the
scan's existing text blocks. These reuse today's `ReportView` (monospaced, Find bar, no wrapping), so the old wall of
text is one click away and Find works exactly as now there.

**Further enhancements accepted from the owner's second message**, sorted into must-have and later (sizes in section
6):
- Must-have: the **summary line** ("what this file is"), **notices** at the top, **neutral text badges** (HDR10,
  HDR10+, HLG, Dolby Vision 8.1, Atmos, DTS:X, Spatial audio, Auro-3D, Lossless, 10-bit, 4K, Spatial video): drawn by
  the app, text always present, no third-party logos (#344 recommendation; names as plain descriptive text, exactly
  as the report already prints them), **friendly units beside exact values**, **per-source progress** ("FFprobe done -
  MediaInfo done - our checks 3 of 5").
- Later: "Copies and joins" section (what a remux to MKV/MP4/MOV/WebM would keep, leave out or refuse, with "Remux
  as..." links: reuses `queue_inspection` and `loss_items`); **compare two files** side by side (differences only,
  helps explain join refusals); badges in the Remuxing/Joining file lists and the Metadata track list (#344 rest);
  an Auro-3D "Check now" button (decodes, so opt-in, D-020 pattern); chapter pictures as thumbnails; #52 single-pass
  whole-file reading; cached whole-file measurements across launches.

---

## 3. Worker side

**One command:** `remux_helper.py --properties <absolute path>` (dispatch entry beside `--metadata-inspect`), code in
a new `src/engine/properties_read.py` (reading and running tools) and `src/engine/properties_model.py` (pure merging: no programs,
no file reads, so golden tests and fuzzing need no media). Python 3.9 compatible (the app runs `/usr/bin/python3`).

**Flow and time limits:**
1. Check the path is a regular file (never follow into a folder; refuse devices and pipes).
2. Start in parallel (thread pool, each tool a `Popen` in its own process group, `start_new_session=True`):
   FFprobe via the existing `probe()` options (limit 30 s), MediaInfo `--Output=JSON --Full` (30 s), MediaInfo text
   and `--Full` text (30 s each). The MediaInfo binary is passed by the app in `MEEDYA_MEDIAINFO` (the bundled one);
   from source the Homebrew `mediainfo` is used; missing means source state `missing`, not a failure of the whole read.
3. As soon as FFprobe and MediaInfo JSON are in (or have failed), merge and publish **model revision 1**.
4. Then our own checks, in parallel, each with its own limit: MKV `mkvmerge -J` for IETF languages and flags (15 s);
   `analyze_movie_hdr` (its existing 15 s frame sample); `embedded_caption_capability` (existing 20 s); spatial,
   lossless and IAMF tests (no reads); `recording_details` for QuickTime-family files; `chapter_files.read_document`
   (30 s); web-optimised check (top-level boxes only). Auro-3D only from an earlier detection already known for this
   file; otherwise "not checked". Publish **revision 2**.
5. Overall limit 60 s. Anything unfinished is killed (whole process group) and named in Sources and a notice ("Our
   HDR check did not finish within 15 s; HDR details come from MediaInfo").

**Output (bounded, D-150):** each revision is written as JSON to a file in the cache folder and only one short line
is printed: `MEEDYA_PROPERTIES_FILE=<path>` plus `MEEDYA_PROPERTIES_STATUS=<text>` lines for progress. No multi-MB
line ever goes through the pipe. Each tool's stdout is read with a cap (64 MB; MediaInfo/FFprobe JSON for a normal file
is 10-20 KB): over the cap the tool is stopped and the source marked "output too large".

**Caching:** folder given by the app in `MEEDYA_PROPERTIES_CACHE` (the app's caches folder, subfolder `Properties`).
Key = SHA-256 of real path, size, modification time in nanoseconds, inode, device, schema number, app build and tool
versions. Only complete results are stored (a timed-out or failed source is retried next time). Bounded to 200
entries or 100 MB, least recently used removed first; these are the app's own reproducible files. The whole-file
measurements store their facts under the same key plus the stage name (later package), so reopening a long film does
not re-measure it.

**Never reads whole files into memory:** the header reads are done by the tools; our readers used here are the
bounded ones (`library.mp4_characteristic_ids`, `recording_details`, top-level box walk, `chapter_files`). Not used
here: `matroska_details.read` (it can read a whole Tags or Chapters element into memory and walks every cluster),
`packet_hashes`, anything decoding. Whole-file passes stay in `media_analysis.py`, which already streams packets into
flat arrays.

**Safe with odd or hostile files:** absolute path argument (never starts with `-`); JSON parse failures mark the
source failed; every string is capped (2,000 characters in the model's friendly value, full text in raw up to the
cap), control characters and text-direction override characters (U+202A-202E, U+2066-2069) shown as visible escapes;
numbers that are NaN, infinite, negative where impossible, or of the wrong type are dropped with an "unreadable value"
note; at most 50,000 facts and 5,000 chapters per list in the grouped view (the rest named and kept in raw); the merge
is fuzzed offline like the other parsers (D-092): random and mutated tool JSON must produce a model or a plain error,
never a crash.

**Whole-file measurements:** `media_analysis.py` keeps its text lines and adds one structured line per stage,
`MEEDYA_ANALYSIS_FACTS=<json>` = `{stage, sections: [{streamIndex|"file", group, facts: [Fact]}]}`, built from the same
numbers as the text (one function computes, two formatters print). Swift inserts these groups into the model by
stream index. Stop, progress and the three check boxes stay exactly as they are (D-020, D-146).

---

## 4. Swift side

**Files:** `src/apple/PropertiesModel.swift` (Decodable model; pure functions for level filtering, search, "only
differences", the text export, section titles; no views, so a window-less test can run it), `src/apple/PropertiesView.swift`
(views), `src/apple/FormatBadge.swift` (the neutral badge, reusable by other tabs later). `MacRemuxHelperApp.swift` changes
only where it must: `propertiesPane` calls `PropertiesView`, `inspectProperties` starts the worker command instead of
MediaInfo directly, `MediaInfoDetail` is replaced by the level and View switches, `BuildApp.command` lists the new
files. Keeping the bulk in new files limits conflicts with the main-window layout work on other branches.

**Layout (top to bottom):**
1. Toolbar row: Choose File..., Switch File, **Level** (Key facts / Standard / Everything), **View** (Grouped /
   MediaInfo / FFprobe / Measurements), search field (grouped view) or Find (raw views), Copy Report, Save Report...
2. Measurement row, unchanged: the three check boxes, Stop / Measure Again, and the honest progress line.
3. Header: file name (middle-truncated, full path on hover), the **summary line** (wraps, selectable), **badges**, and
   the **notices** list (icon plus the word "Problem" / "Worth knowing" / "Information", never colour alone; more than
   three collapse behind "Show all N").
4. Body: `PaneSplit(.horizontal, rule: PaneLayout.propertiesSidebar, sideFirst: true, label: "Sections divider")` with
   the **sidebar** (section list with type symbol, short title and small badges; clicking scrolls the content to
   that section; hide/show with Control-Command-S as in the chapter editor) and the **content** (one `ScrollView` with
   a `LazyVStack` of sections, each a header plus disclosure groups of fact rows, so search, copy and scrolling cover
   the whole file). New rule: `propertiesSidebar`, side minimum 180, main minimum 420, standard 22 % of the width
   kept between 200 and 300 points, remembered as `paneSize.properties.sidebar`, double-click resets. The body takes
   every point the window gives it, matching D-139's "main pane takes all growth" and D-180's sidebar-of-sections
   pattern.
5. Source status line at the bottom: "FFprobe 9.1 - done - MediaInfo 26.10 - done - our checks - 3 of 5" while
   reading, then a quiet summary; a failed or timed-out source is said in words.

**Fact row:** label column (secondary colour, right-aligned, width from the longest label in view, capped) and the
value (`Text(verbatim:)`, selectable, so tag text can never be read as Markdown or a link), exact value under it at
Everything, a "differs" mark (symbol plus the word in its accessibility label) with a popover of every source's value
and the rule, source chips shown when **View > Show Sources** is on (off by default, remembered). Values longer than
the cap end with "Show all" opening a scrolling popover.

**Accessibility:** each fact is one element: "Channels, 6, 5.1, from MediaInfo and FFprobe" (plus "sources differ"
when they do); section and group titles have the header trait; disclosure groups announce open/closed; badges are
read as their text with the one-sentence explanation as help; notices read their severity word first; the divider is
VoiceOver-adjustable (PaneSplit already does this); full keyboard use: sidebar list, search field, Tab through groups;
Dynamic Type is not a macOS concept but the rows use the system font sizes, not fixed points.

**Drop, history and D-021:** unchanged behaviour: drop one file, Switch File history of 20, a file added on another
tab is read when Properties next opens. The in-memory model for each of the 20 history files is kept, so switching
back is instant; the worker cache covers relaunches.

**Reuse by other tabs:** `PropertiesModel` gives each stream a summary line and badges. Must-have reuse: none beyond
Properties (to keep the first build contained). Later: the Metadata track list shows the stream's summary line and
badges from the cached model and a "Show in Properties" link per track; Remuxing and Joining file lists show badges
(#344); the "Copies and joins" section links to Remuxing with the format chosen; Compare uses two models side by side.

---

## 5. Tests and documentation

**Tests (generated files only; HOME and TMPDIR scratch; `preference_guard` as the other tests):**
- `tests/make_properties_fixtures.py` generates small media with FFmpeg (the four samples described in section 0,
  plus an MP4 with two chapter lists and a TS with two programmes) and stores the **tool outputs** (FFprobe JSON,
  MediaInfo JSON and text, our facts JSON) under `tests/fixtures/properties/<case>/`. Golden tests run the pure merge
  on the stored outputs, so a tool upgrade never breaks them; regeneration is a deliberate step.
- `tests/test_properties_model.py`: golden `expected.json` per case for the merge rules (each row of the preference
  table has at least one case where the sources differ: HDR10 missing in FFprobe, `en-GB` vs `eng`, `fre` vs `fr`,
  E-AC-3 "32 bits" hidden, MP4 chapter track moved to Chapters, unmatched MediaInfo entries kept); partial cases
  (MediaInfo missing, FFprobe failed, our checks timed out) still produce a model that says so; hostile cases
  (control and direction characters, a 100,000-character tag, 10,000 chapters, NaN and wrong types); a fuzz class
  joining `tests/test_fuzz_parsers.py`.
- `tests/test_properties_read.py`: the command end to end on generated media (skipped without the tools); fake tools
  (small scripts that sleep, print too much, exit with an error, print broken JSON) prove the time limits, the output
  cap, the process-group kill and the partial result; cache hit, cache miss after the file changes, failed sources not
  cached, the size bound.
- `tests/test_media_analysis.py` extended: the structured facts equal the text figures for the same run.
- `tests/properties_model_check.swift` (window-less, built with the model file): decoding every golden model, level
  filtering counts, search, "only differences", text export matches a stored text.
- `tests/properties_layout_check.swift` + `tests/test_properties_view.py`: the real `PropertiesView` hosted in windows
  never shown at 1440x900, 1920x1080 and the smallest window size: sidebar width equals the rule's standard, the
  content gets every other point, no fact label truncated at Standard for the golden MKV, accessibility element count
  equals the facts shown; plus source checks (BuildApp lists the new files, `Text(verbatim:` used for values,
  `PaneSplit` used, accessibility labels present, no `HSplitView`).
- Full suite and the Swift type check with the BuildApp list before each commit. No app launch is claimed; a human
  click-through issue is opened for it.

**Documentation (same packages, not a later sweep):** `docs/USER_GUIDE.md` "Properties" rewritten (levels, view
switch, search, sources and "differs", notices and badges, copy and save formats, the measurements now appear in each
track); in-app help topic in `src/apple/HelpGuide.swift` (D-039); `README.md` "File properties"; `docs/PROJECT_PLAN.md`
last section; `docs/HANDOFF.md`; the JSON schema described in `docs/properties-json.md` (it is an export format people
may script against); issue #349 comments at each landing; new issues for every later package.

**Decision files** (take the next free numbers across all open branches at build time; D-154 to D-158, D-170,
D-175/176 and D-180 are already taken on branches, so the suggestion is a block from **D-190**):
- D-190 Properties shows our own grouped view built from our analysis, MediaInfo and FFprobe; each tool's own output
  stays one click away (View switch). Extends D-020.
- D-191 Which source wins for each kind of fact; differing values are always shown with every source's value; nothing
  any source states is dropped.
- D-192 Reading for Properties: one worker command, tools in parallel with time limits, partial results said by name,
  bounded output through a file, a cache keyed on the file's identity and tool versions; only the opt-in whole-file
  stages read the whole file.
- D-193 Levels of detail Key facts / Standard / Everything replace Standard / Full; changing level never reads the
  file again.
- D-194 Save Report writes grouped text or JSON (schema 1, documented); raw tool outputs can be saved too.
- D-195 Notices and a summary line at the top; neutral text badges drawn by the app, no third-party logos (applies
  the #344 recommendation to Properties only).

---

## 6. Packages for builders

Builders: **Sonnet, Medium effort**, branch `feature/properties-view` from `main` in its own worktree. Reviews: **Opus**,
one round, then fixes and a re-check of the fixes only (stop rules). Minor version rises (D-004). Sizes: S under 300
lines, M 300-800, L 800-1,500 (code plus tests).

**Must-have, in order:**

| # | Package | Size | Model | Depends on | Opus review |
|---|---|---|---|---|---|
| P1 | `properties_model.py`: schema, normalisers, preference table, fact catalogue (ids, labels, groups, levels), conflict marks, summary line, badges, notices from facts and cross-checks; fixtures generator; golden and fuzz tests | L | Sonnet | - | **Yes** (the rules) |
| P2 | `properties_read.py` + `--properties` dispatch: parallel tools, limits, process groups, output caps, revisions through files, cache; tests with fake tools | M | Sonnet | P1 | **Yes** (process and safety), reviewed together with P3 |
| P3 | `media_analysis.py` structured facts line beside the text; tests | S | Sonnet | P1 (fact shape) | with P2 |
| P4 | `PropertiesModel.swift`: decoding, filters, search, text export; window-less check | M | Sonnet | P1 | with P5 |
| P5 | `PropertiesView.swift`, `FormatBadge.swift`, PaneSplit rule, app wiring (worker call, history models, View and Level switches, save formats), accessibility; layout test | L | Sonnet | P2, P3, P4 | **Yes** (UI, accessibility, layout) |
| P6 | Documentation and decision files D-190 to D-195, README index rows, help topic, HANDOFF, issue comments; new issues for later packages and a click-through issue | S | Sonnet (Haiku can do the index rows) | P5 | Read in the P5 review |

P2 and P3 can run in parallel after P1; P4 can start once P1's schema is frozen (P1 commits the schema and a sample
model first). Commit and push after each package; each commit says "not yet reviewed" until its review.

**Later (each its own issue, in this order):**

| # | Package | Size | Opus review |
|---|---|---|---|
| L1 | "Copies and joins" section: per output format what is kept, left out or refused, with "Remux as..." links (reuses `queue_inspection`, `loss_items`); runs as a further revision with its own limit | M | Yes |
| L2 | Compare two files side by side, differences first | M | Yes |
| L3 | Whole-file measurements cached across launches (same cache key plus stage) | S | No (fold into next review) |
| L4 | Badges in Remuxing/Joining lists and Metadata track list; "Show in Properties" from Metadata tracks (#344 rest) | S | No |
| L5 | Auro-3D "Check now" in Properties (decodes, opt-in) | S | No |
| L6 | #52 one pass for several tracks in the whole-file scan | M | Yes |
| L7 | Chapter pictures as thumbnails in the Chapters table | S | No |

---

## 7. Questions for the owner

**None.** Everything above is settled by the request and the owner's principles, applied and listed here so it can be
checked:
- Grouped view is the default; each tool's own report stays one click away (never lose information).
- Standard / Full becomes Key facts / Standard / Everything, default Standard (a preference with a safe default).
- When sources disagree, both are shown, with the chosen one first and the reason (when unsure, keep both and say).
- Source labels per fact are a setting, off by default; the "differs" mark is always on.
- Sizes are shown as Finder shows them, with exact bytes beside; the raw MediaInfo text keeps its own units.
- Badges are the app's own neutral text badges; no logos (#344 recommendation).
- Decoding stays opt-in (D-020); Auro-3D shows "not checked" rather than decoding on open.
- The "what each format would keep" section and comparing two files are later packages, not part of the first
  build, so the first build lands sooner.
