# Build 91: black-bar and crop hints (issue #618)

**Closed:** built (`77355b4c`, `9a45a652`); in internal test builds only. Smaller points: #634.

Plan written 18 December 2026 by Opus (planning tier, D-001 rule of the owner's global instructions). Not yet reviewed.
Branch `b91-crop`, from `b90-sing` at 6d63830. Tracker: [#618](https://github.com/MeedyaSuite/MeedyaMuxer/issues/618).
Builder: Sonnet at Medium effort, one stage at a time. Reviews: Opus.

## 1. What the owner asked, and how this plan reads it

The owner asked (18 December 2026, #618) whether MKV, MP4 and MOV can switch picture shape or crop during a video, and
whether we can note such changes, for example a letterboxed intro, so that players fill the screen. D-461 put confirmed
notes in a readable, shared section of the `.meedyameta` file. The owner then asked us to look at writing the change into
the video stream too, "even if support is limited", and after the research comment on #618 said:
**"Let's build support/functionality for 1-4".**

The #618 research comment numbered four realistic items:

1. **Read** crop and picture-area signals that a file already has (AFD, Dolby Vision Level 5, MP4 `clap`, MKV
   `PixelCrop`) into the shared section `com.meedyasuite.display`, naming where each came from.
2. **Whole-film bars only**: a fixed MKV `PixelCrop` or a single `clap` on an MP4 or MOV with one picture description.
3. **Dolby Vision Level 5** for video that already has Dolby Vision (never added just for Level 5).
4. **AFD** for H.264 and HEVC, through our own small writer and a rewrite that keeps every time stamp.

Items 2 to 4 write stretches of black bars that a person has **confirmed**. Nothing confirms a stretch today: the
detection, the before-and-after review and the saving of confirmed stretches (the first step D-461 and #618 already
describe) are not built. So this plan reads "1-4" as covering **all of**: reading signals, detection with review and
saving to the sidecar, the whole-film crop, Dolby Vision Level 5 and AFD. Stages 4 and 5 (detection and review) are
added because items 2 to 4 cannot work without them.

**The owner can narrow this.** Each writer stage (6, 7, 8) stands alone. Dropping AFD, for example, means not building
stage 8; nothing else changes. The plan states this mapping in its first decision (D-462) so it can be superseded cleanly.

**How much it helps, said plainly** (from the #618 measurements): Apple's players ignored every embedded signal they
decoded correctly. FFmpeg reads AFD but does not act on it. Level 5 and AFD reach only some televisions. FFmpeg-based
players (mpv, VLC, Plex, Infuse may vary) honour MKV `PixelCrop` and MP4 `clap`. The sidecar, read later by a MeedyaPlayer
"fit the active picture" option, stays the main route. The guide text in each stage says this in one sentence.

## 2. Rules every stage keeps

- **Opt-in, default off.** Every writer is a switch that starts off, in a file's options and in Batch Defaults. The one
  new Setting starts off. Detection runs only when the person asks for it.
- **The original is never touched.** Writers change only the new file the job makes. Notes go into the `.meedyameta`
  file, never into the source video.
- **Re-read and check, or save nothing.** Every write is read back with an independent reader and compared with what
  was meant. If anything differs, the new file (or the new `.meedyameta`) is not kept, the Run Log says why, and the
  original and any old sidecar stay as they were.
- **Never crop without a before-and-after view** (D-133). Only stretches a person ticked and saved are ever written
  into a video. Unconfirmed detections are shown, never written into a video, and not written into the readable section.
- **Keep what is already there** (D-105). If a source already carries a signal of the same kind (AFD, Level 5, a crop
  or `clap`), the matching writer switch is greyed with the reason; the source's own signal is kept.
- **Times are whole nanoseconds, numbers have no fractions** (D-262). Crop boxes are in stored pixels.
- **Untrusted input** (D-257): every number read from a file, a tool or a sidecar is range-checked before use.
- **No unlicensed code** (D-117): AFD is written from public standards (ATSC A/53 Part 4, SMPTE ST 2016-1, ETSI TS 101
  154 Annex B). Level 5 is written by dovi_tool (MIT). Cropdetect is part of the person's own FFmpeg (D-200).
- **Built here, shared later** (D-307, D-306): MeedyaMuxer ships its own working version; the reusable parts are filed
  as MeedyaSuite-core issues (section 6), not moved now.

### Facts measured while planning (so the builder does not re-check them)

- **dovi_tool IS bundled.** The brief said it is not, but `BuildApp.command` copies the Homebrew `dovi_tool` into
  `Contents/MacOS` and its MIT `LICENSE` into `Contents/Resources/HDR Tool Notices` (README, "App bundles include
  `dovi_tool`"). `find_hdr_tools` in `src/engine/remux_helper.py` looks at `MEEDYA_DOVI_TOOL`, then the bundled copy,
  then Homebrew and `PATH`. This Mac has `dovi_tool 2.3.4`. **So no build or licence-notice change is needed**; stages
  that need it reuse `find_hdr_tools`, `ensure_hdr_tools` and the existing "needs the dovi_tool program" greying.
- `dovi_tool extract-rpu` reads a pipe (`-`), an MKV track (`-t`), and stops after N frames (`-l`).
  `dovi_tool export -d level5=<file>` writes the Level 5 ranges. `dovi_tool editor -j <json>` takes an `active_area`
  block (#618 research used `l5edit.json`: presets plus frame-range edits).
- The existing HDR rewrite already does the "timestamp-safe" part: the video is copied once into a video-only MP4
  (`hdr_copy_arguments`), samples are rewritten in place by `hdr_metadata.rewrite_mp4_samples` (the sample table, so
  every time, is kept) and walked sample by sample by `verify_converted_samples`. Dolby Vision RPUs are kept in
  **decode order** for the 7 to 8.1 change (`convert_rpus_to_81`, `ranks = list(range(count))`).
- `image_rules.bars_offer` is the D-133 rule (two opposite sides, each at least 2%, within 2% or 4 pixels of each
  other, at least half the picture left). `image_rules.prepare(..., detect_bars=True)` measures bars on a full-size
  picture with the D-133 row rule. Both are reused, so a "black bar" means the same thing everywhere in the app.
- `meedyameta_write.set_analysis_block` already changes exactly one extension key of one entry, re-reads the temporary
  file strictly and checks the old file did not change before replacing it. It is the model for the new writer.
- `src/engine/matroska_details.py` reads `PixelCrop*`; `matroska_keep.VIDEO` maps them to mkvpropedit names
  (`pixel-crop-top` and so on); `properties_ours.mp4_entry_signals` reads `clap` (width and height only today).
- The user guide may not use `####` headings, tables, code fences or nested bullets (`tests/test_user_guide.py`). New
  Settings labels and buttons must appear in the guide (`tests/test_guide_coverage.py`). The Settings window has
  exactly 11 pages; do not add one.

### How each stage is built, tested and landed

- Python: app Python is `/usr/bin/python3` 3.9.6, so no `match`, no `X | Y` type hints, no 3.10 features.
- Every new function and every new Swift function gets a comment saying what it does, its input, output and errors,
  in the style of the file it sits in (the audit check `tools/audit-checks/check_comment_coverage.py` enforces it).
  Backtick every identifier in any SQL (none is expected in this work).
- Focused tests: `PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest <module>` from the worktree root.
- At the end of every stage: the focused modules, then the full suite once
  (`/usr/bin/python3 -I -m unittest discover -s tests` with a scratch `HOME` and `TMPDIR`, as `docs/plans/run-plan.md`
  does; it takes about 45 minutes), then `python3 tools/audit-checks/check_decisions_recorded.py` and
  `python3 tools/check_meedyameta_vectors.py`. The suite had 3 failures before this work (HANDOFF, run on 49858d4); report
  them as pre-existing if they are the same three, and any other failure as this stage's.
- Swift: compile with the same `swiftc` type-check the Swift tests use (for example `tests/test_properties_view.py`).
  **Do not launch the app.** Windows that were not clicked are reported as not tested and listed on one tracker issue.
- Media in tests: **synthetic clips only**, generated in a temporary folder at test time with the FFmpeg the tests
  already use (`testsrc2`, `pad`, `concat`, `libx264`, `libx265` with B-frames). Tests that need an encoder or dovi_tool
  skip with a clear reason when it is missing. Real films may be read for a manual check only, from a scratch copy,
  never written beside.
- Each stage is one or more commits ending "Not yet reviewed", pushed to `origin b91-crop` (standing approval for
  working branches). No pull request, merge, tag or release. Do not touch `build/test/` or `/Applications/MeedyaSuite`.
- Decision numbers below assume D-462 is next free. Before writing a decision, check `docs/decisions/README.md` on this
  branch and on any other live branch (`git for-each-ref` over `refs/heads` and `refs/remotes`); if a number is taken,
  use the next free one and change this plan's references in the same commit.
- Each stage updates `docs/HANDOFF.md` (overwrite, one screen) and comments on #618 with what landed, the commit hash
  and what was not tested. Anything deferred becomes a tracker issue in the same action.

## 3. Stages at a glance

Ordered so that the parts that could hurt a person's files come last.

| Stage | What | Engine | Swift | dovi_tool | Decision |
|---|---|---|---|---|---|
| 1 | Decisions and the specification of the shared section | no (constant only) | no | no | D-462, D-463 |
| 2 | Read, check and write the shared section; carry it to the output's sidecar | yes | no | no | (D-463) |
| 3 | Read signals already in a file; show them in Properties; one Setting | yes | Settings switch; Properties rows only if needed | reads Level 5 | (D-463) |
| 4 | Detect black-bar stretches during a picture pass | yes | no | no | D-464 |
| 5 | Review screen, confirm and save stretches | small | review sheet, Properties button | no | (D-464) |
| 6 | Write whole-film crop (MKV `PixelCrop`, MP4/MOV `clap`) | yes | file and batch switch | no | D-465 |
| 7 | Write Dolby Vision Level 5 into video that has Dolby Vision | yes | switch in Video HDR | yes | D-466 |
| 8 | Write AFD into H.264 and HEVC | yes | file and batch switch | no | D-467 |

Dependencies: 2 needs 1. 3 and 4 need 2 only for saving (their reading parts do not). 5 needs 2 and 4. 6, 7 and 8 need
2 (their tests write sidecar fixtures directly), and need 5 only for a person to use them in the app. 6, 7 and 8 do not
depend on each other.

## 4. The stages

### Stage 1: decisions and the specification (documents only)

**Files.**
- `docs/decisions/462-black-bar-and-crop-hints-are-read-detected-confirmed-and-written-only-on-request-into-a-new-copy.md`
- `docs/decisions/463-the-shared-display-section-of-a-meedyameta-entry-holds-black-bar-stretches-with-their-source.md`
- `docs/decisions/README.md`: two new rows; the D-461 row's status becomes "in force; its rule against changing the
  video's own data narrowed by D-462" (follow the D-441 row's wording pattern). Never edit the D-461 file itself.
- `docs/specs/meedyameta.md`: 13.2 names a second suite-shared key; new **13.6** (below); 18.3 gains the new Setting;
  20 (privacy) says the section holds numbers and words from a fixed list only.
- `src/engine/meedyameta.py`: one constant, `DISPLAY_EXTENSION = 'com.meedyasuite.display'`, beside
  `ANALYSIS_EXTENSION`, with a comment.

**D-462 says** (question, answer, rules out, where, supersedes): the owner's "1-4" read as described in section 1 of
this plan, and that the owner may narrow it. Every writer is opt-in and off by default, works on the new copy only,
is re-read and checked, and nothing is kept if it differs. Only stretches a person confirmed are written into a video.
**It supersedes D-461 in part**: D-461 ruled out "changing the video's own data to follow a letterbox change". D-462
allows three narrow writes on a new copy (whole-film container crop, Dolby Vision Level 5 in existing Dolby Vision, AFD
messages) and keeps ruling out: crop inside the codec settings (H.264 SPS or HEVC conformance window), a `clap` per
section of an MP4 (FFmpeg applies it to the whole track), pan-scan, HEVC default display window and AV1 render size.
Reason, quoted from #618: the owner asked to support the in-stream route "even if support is limited".

**D-463 says**: the shape of `com.meedyasuite.display` (spec 13.6), applied from D-461, D-262 and D-253; that signals
read from a file are copied into it only when the new Setting is on (off by default); that confirmed stretches are
written when the person presses Save in the review sheet, even if automatic `.meedyameta` files are off, because
pressing Save is the request (the sheet names the file it writes).

**Spec section 13.6 (text the builder writes, in the spec's own style):**

```json
"extensions": {
  "com.meedyasuite.display": {
    "version": 1,
    "video": 1,
    "stored": { "width": 1920, "height": 1080 },
    "runs": [
      { "start": 0, "end": 95000000000, "crop": { "left": 0, "top": 138, "right": 0, "bottom": 138 },
        "source": "detected", "confirmed": true, "confidence": 96 },
      { "start": 0, "end": 7215000000000, "source": "afd", "code": 4, "confirmed": false, "confidence": 100 }
    ]
  }
}
```

- `version`: whole number; this spec defines 1. A larger one is kept as it is and not used (13.1).
- `video`: which video track, counted from 1 among the file's video tracks (1 is the main video). Version 1 writes the
  main video only.
- `stored`: the stored picture size when the section was written. A reader whose file has another stored size uses no
  run (the notes describe another picture) and keeps the section.
- `runs`: at most 10,000, sorted by `start`. Each run:
  - `start`, `end`: whole nanoseconds of presentation time from the start of the file, as chapter times (8.3);
    `0 <= start < end <= 2^53 - 1`; `end` is the time of the first picture after the run (or the file's duration).
  - `crop`: four whole numbers of stored pixels cut from each side; `left + right < width`, `top + bottom < height`,
    and at least half the picture remains (D-133). Required, except for `source` `afd` when the AFD code does not fix
    an exact shape (for example code 4, "wider than 16:9"); a reader that crops ignores a run without `crop`.
  - `source`, from a fixed list: `detected` (found by a MeedyaSuite picture analysis), `person` (drawn by hand;
    reserved, not written by version 1), `afd`, `dolby-vision-level5`, `mp4-clap`, `mkv-pixelcrop`. An unknown word
    keeps the run, unused.
  - `confirmed`: true only when a person accepted the run after a before-and-after view (D-133). Version 1 writes
    `detected` runs only when confirmed.
  - `confidence`: whole number 0 to 100. For `detected`, the share of the run's pictures whose own measurement agreed
    with the run's box. For a signal read from the file, 100 ("exactly what the file says", which may still be wrong).
  - `code`: AFD code 0 to 15, only with `source` `afd`.
  - Runs with the same `source` do not overlap; runs of different sources may.
- **What a player does**: use confirmed runs; where none covers a time, it may use read signals; never anything when
  `stored` differs. Unknown members are kept (13.1).
- **Writers**: a writer replaces only a readable version-1 section, keeps runs of sources it did not produce, and keeps
  (and does not write over) a section it cannot read, with reason `display-kept`.
- **Switch** (18.3): "Copy picture-area signals into the .meedyameta file", off by default.

**Tests.** None new (documents). The register check must pass.

**Docs.** Spec only. No guide text yet (nothing a person can use).

**Proof.** `check_decisions_recorded.py` passes; the spec renders; the D-461 file is byte-identical to 6d63830
(`git diff 6d63830 -- docs/decisions/461-*` is empty).

**Stop rule.** Documents only. If writing D-462 shows that a recorded decision other than D-461 forbids any of the three
writes, stop and report the decision and sentence; do not reword around it.

### Stage 2: the shared section in the engine

**Files.**
- New `src/engine/display_section.py`.
- `src/engine/meedyameta_write.py`: generalise `_attempt_block` into `_attempt_extension(destination, identity, key,
  record, can_replace, limits, generator, now, kept_reason)`; `set_analysis_block` calls it with the analysis key and
  keeps its exact behaviour and messages. Add `set_display_section(...)`. Inside `_attempt_extension`, after `_verify`,
  open the temporary file with the strict reader, find the same entry and compare `extensions[key]` with `record`;
  if they differ, raise `WriteRefused('verify-failed', ...)` before `os.replace`, so nothing is saved.
- `src/engine/meedyameta_sidecar.py` (the `Plan` that builds the output's entry): carry the source entry's display
  section into the output's entry.
- `tests/vectors/meedyameta/`: one valid vector and hostile vectors for the section; `docs/specs/meedyameta.schema.json`
  gains the section's shape (check whether `src/engine/meedyameta.schema.json` is a copy that must match; the vector
  check names the canonical one).

**Interface (`display_section.py`).**
- `parse(record, stored=None) -> (runs, problems)`: checks a section record (version, members, every number a real
  `int` and not `bool`, ranges, order, overlap within a source, crop rule, run count). Returns the usable runs as plain
  dicts and a list of plain-English problems. Never raises on bad data; a section with any problem in its required
  members gives no runs.
- `make(video, stored, runs) -> dict`: builds a version-1 record (sorted, checked; raises `ValueError` on a bad run).
- `merge(old_record, new_runs, sources) -> dict`: keeps every run whose source is not in `sources`, and every unknown
  member of the old record, in order; replaces runs of `sources`. For `detected`, a new run replaces older detected runs
  it overlaps and keeps the rest.
- `can_replace(existing) -> bool`: true only for a readable version-1 section.
- `usable(record, stored, duration_ns) -> list`: confirmed runs first, then read signals, for writers and players.
- `save(media_path, runs, sources, tools) -> WriteResult`: works out the identity with `meedyameta_sidecar.identity_of`;
  if there is no entry for this file yet, makes one the usual way (see `chapter_summary._make_entry`); then calls
  `set_display_section`. Raises `meedyameta_write.WriteRefused` with its plain message.
- `shift(record, offset_ns, length_ns) -> dict or None`: for a trimmed output, moves runs by the trim start and clips
  them to the new length; drops runs that fall outside.

**Carrying to the output's sidecar.** When the app writes the output's `.meedyameta` (existing setting), the source
entry's section is copied into the output's entry: unchanged for a whole-file remux; `shift`ed for a trim (use the same
offset the chapter times use); not carried for a join, with one Run Log line, "Black-bar notes are not carried into
joins yet." (file a tracker issue for joins in the same commit). Picture-changing jobs (a re-encode that changes the
stored size) do not carry it; `stored` would not match anyway.

**Tests** (`tests/test_display_section.py`).
- The valid vector parses to the expected runs; every hostile vector gives no runs and a problem: crop larger than the
  picture, less than half left, fractions, `true` as a number, `start >= end`, overlapping runs of one source, 10,001
  runs, unknown version (kept, unused), unknown source word (kept, unused), `stored` different from the file.
- `merge` keeps other sources and unknown members in order; replacing detected runs by overlap.
- `set_display_section` changes only its one key: every other entry byte for byte, the analysis block untouched, other
  apps' extensions untouched (copy the matching `set_analysis_block` tests in `tests/test_meedyameta_write.py`).
- Refusals: no manifest, read-only (newer major version), conflict, unreadable section kept (`display-kept`), and the
  new `verify-failed` path (monkeypatch the record between composing and verifying; the old file must be unchanged).
- Carrying: remux keeps the section; trim shifts and clips; join drops it with the Run Log line.
- All existing `tests/test_meedyameta_*.py` pass unchanged.

**Docs.** `docs/specs/meedyameta.md` "Where" lines; `docs/decisions/463-*` "Where" points at the code (written in stage
1 as "not built yet"; add a new decision only if the design changed; otherwise the README is not touched).

**Proof.** The tests above; the vector check; the full suite.

**Stop rule.** If generalising `_attempt_block` changes any existing `set_analysis_block` test result or message, undo
the generalisation and write `set_display_section` as a separate copy instead; do not edit those tests.

### Stage 3: read signals a file already has

**Files.**
- New `src/engine/display_signals.py`.
- `src/engine/properties_ours.py`: `display_facts(worker, path, movie)`, and `mp4_entry_signals` also returns the `clap`
  offsets (keep its current return members unchanged).
- `src/engine/properties_model.py`: the facts appear in the Video section. Check how `PropertiesView.swift` renders
  facts; if rows come from the model generically, no Swift change is needed here.
- `src/apple/SettingsStore.swift` and the Settings page that already holds the `.meedyameta` options: one switch;
  pass `MEEDYA_KEEP_DISPLAY_SIGNALS` = `1`/`0` to the worker, the same way `MEEDYA_OFFER_BARS` is passed.
- The step that writes the output's `.meedyameta` (stage 2's carrying point): when the setting is on, read signals from
  the **output** after it has been written and checked, and `merge` them in with
  `sources = {afd, dolby-vision-level5, mp4-clap, mkv-pixelcrop}`.

**Interface (`display_signals.py`).**
- `container_signals(path, movie) -> list of runs`: MKV `PixelCrop*` of the main video via `matroska_details`; MP4/MOV
  `clap` (converted to left/top/right/bottom, rounded inward so the crop is never larger than the box says). One run
  covering the whole duration, `source` `mkv-pixelcrop` or `mp4-clap`. A crop that breaks the D-133 half-picture rule
  is reported as a note, not a run.
- `afd_codes(path, stream, tools, limit_pictures=None) -> list of (picture index, code or None)`: reads the video's
  packets without decoding (copy to Annex B on a pipe, the way `stream_hdr_sets` reads HDR messages), finds SEI
  "user data registered" messages (payload type 4) with country `0xB5`, provider `0x0031` and identifier `DTG1`, and
  takes the 4-bit code when `active_format_flag` is 1. H.264 and HEVC only. Emulation-prevention bytes are removed
  before parsing; a short, long or malformed message is skipped and counted.
- `afd_runs(codes, frame_times, stored, sar) -> list of runs`: joins equal codes into runs; sets `crop` only for codes
  with an exact shape inside the coded frame: 9 (4:3 centred), 10 (16:9 centred), 11 (14:9 centred) computed from the
  display aspect; code 8 means "the whole frame" and makes no run; others give a run with `code` and no `crop`.
- `level5_runs(path, stream, dovi_tool, frame_times, limit_pictures=None) -> list of runs`: `dovi_tool extract-rpu`
  (pipe or `-t` for MKV, `-l` for a sampled read) then `dovi_tool export -d level5=<file>`; offsets become `crop`;
  all-zero offsets make no run (Properties says "Level 5 present: whole picture").
- `read_signals(path, movie, tools, mode) -> {'runs': [...], 'notes': [...]}`: `mode` is `sampled` (Properties: the
  first 2,000 pictures, plus 500 pictures at a quarter, half and three quarters of the file) or `full` (job time).
  Sampled runs carry the note "on the sampled pictures" and are never saved to the sidecar.

**Properties wording** (read-only rows in the Video section):
- "Picture area (MKV crop): 138 pixels cut above and below, whole film"
- "Picture area (MP4 clean aperture): shows 1920 by 804 of 1920 by 1080"
- "Picture-shape flag (AFD): 16:9 picture centred (code 10), on the sampled pictures"
- "Dolby Vision picture area (Level 5): 140 pixels above and below, from 0:00:00 to 1:35:12, on the sampled pictures"
- "Black-bar notes in the .meedyameta file: 1 confirmed stretch (0:00:00 to 0:01:35)"
- When dovi_tool is missing: "Dolby Vision picture area not read: the dovi_tool program was not found."

**Setting wording.** Label: **Copy picture-area signals into the .meedyameta file**. Help text under it: "When the
app writes a .meedyameta file, it also notes any crop or picture-area signals found in the video (AFD, Dolby Vision
Level 5, MP4 clean aperture, MKV crop), naming where each came from. Reading them takes one extra pass over the video
for AFD and Dolby Vision. Off by default."

**Tests** (`tests/test_display_signals.py`, plus a fixture maker `tests/make_display_fixtures.py`).
- Unit, no media: AFD message parsing on byte strings (good, truncated, wrong length, emulation bytes, flag 0, wrong
  provider); code-to-crop for 1920x1080 and 720x576 with SAR; Level 5 JSON parsing with hostile values (negative,
  larger than the picture, non-integer, missing keys).
- Synthetic media (skip when the tool is missing): an MKV with `mkvmerge --cropping 0:0,138,0,138`; an MP4 with a
  `clap` (FFmpeg writes one from an MKV crop on recent versions; skip if it does not); H.264 and HEVC clips with AFD in
  the first half (the fixture maker carries a small Annex B inserter based on the #618 scratch `afdinsert.py`, kept in
  `tests/`, not in the app); an HEVC Dolby Vision 8.1 clip made with `libx265`, `dovi_tool generate` (Level 5 in the
  config, as the scratch `gen.json`) and `dovi_tool inject-rpu`. Each is read back with the expected runs.
- Properties: `display_facts` gives the rows above for each fixture; the setting on writes `merge`d runs into the
  output's sidecar; off writes none.
- Guide coverage passes with the new label.

**Docs.** `docs/USER_GUIDE.md`: a new `### Black bars and picture area` topic under the Properties chapter (plain
paragraphs, no `####`, no table): what the rows mean, that many players ignore these signals, the Setting.
`docs/properties-json.md` if the model JSON gains members. Spec 13.6 "Where".

**Proof.** The tests; a manual read-only Properties-model run (worker only, no app launch) on one real letterboxed film
from a scratch copy, reported with what it showed.

**Stop rule.** If a full read for AFD or Level 5 of the synthetic 60-second clip takes more than 10 seconds, or the
sampled read in Properties more than 3 seconds, stop and report the timings; do not add caching or threads in this stage.

### Stage 4: detect black-bar stretches

**Files.**
- `src/engine/chapter_signals.py`: in `picture_graph`, branch `a` gains
  `cropdetect=limit=24:round=2:reset=1:skip=0` between `blackframe` and `metadata=mode=print` (24 is D-133's level;
  `round=2` because the default 16 would hide real edges; `skip=0` so the first pictures are measured).
  `parse_picture_stats` also collects `lavfi.cropdetect.x1`, `y1`, `x2`, `y2` per picture (65535 when missing). The store
  gains one part, `crop` (four unsigned 16-bit numbers per picture, at the looked-at size), and the header records the
  looked-at width and height. Raise `VERSION` to 2 (old stores are then simply not found). `chapter_summary` does not
  change: crop data does not go into the sealed analysis block in this build (file an issue: "keep unconfirmed
  detections in the analysis block", D-461 allows it).
- New `src/engine/letterbox.py`.
- `src/engine/remux_helper.py`: a worker command `--find-black-bars` (follow the pattern of the chapter-analysis job:
  JSON job in, progress lines and one JSON result out).

**Interface (`letterbox.py`).**
- `picture_bars(crop, look_w, look_h) -> list of {'top','bottom','left','right'} or None` per picture.
- `find_runs(times, bars, black, look_size, min_ns=2 * NS, gap_ns=NS // 2) -> list of runs` at the looked-at size:
  a picture qualifies when `image_rules.bars_offer` would offer a crop for it; consecutive qualifying pictures whose bars
  are within 2 looked-at pixels of the run's first picture form a run; pictures that are at least 98% black (`black`
  from the store) neither end nor start a run (fades and black gaps are bridged); runs shorter than `min_ns` (2 seconds)
  are dropped; runs of the same box separated by less than `gap_ns` are joined. At most 1,000 runs.
- `refine(path, stream, run, stored, tools, folder) -> run or None`: grabs three full-size pictures at a quarter, half
  and three quarters of the run (exact seek, PNG), measures each with `image_rules.prepare(..., detect_bars=True)`,
  takes the **smallest** bar on each side across the three (never crop real picture), and applies `bars_offer` at full
  size; if it no longer qualifies the run is dropped. If `prepare` returns a smaller size than stored, scale the bars to
  stored pixels rounding inward. The middle picture and its cropped copy (made with `prepare(..., crop=...)`) are kept in
  `folder` for the review sheet.
- `confidence(run, bars) -> int`: share of the run's pictures whose looked-at bars agree with the run's box, 0 to 100.
- `find_black_bars_job(job) -> dict`: runs the picture pass (reusing a cached store when there is one), then
  `find_runs`, `refine` and `confidence`; returns runs with times, crop, confidence, the plain sentence from
  `bars_offer` (for example "Black bars found above and below (138 pixels each).") and the two picture paths.

**Tests** (`tests/test_letterbox.py`; extend `tests/test_chapter_signals.py`).
- Pure: `find_runs` on made-up arrays: a 2.0-second run kept and a 1.9-second one dropped; a black fade inside a run
  bridged; two boxes give two runs; noise of one pixel tolerated, of three not; pillarbox and window box.
- Synthetic media: a 1280x720 clip whose first 2 seconds are 1280x528 padded (black bars of 96 rows), then full frame,
  at 24 and 25 pictures a second, H.264 and HEVC with B-frames. The run starts at 0 and ends at the first full-frame
  picture **exactly**, and the refined crop is top 96, bottom 96. A clip with a 4:3 pillarbox in the middle 3 seconds. A
  dark full-frame scene (a night shot) gives no run.
- The store round trip with the new part; a VERSION 1 store is ignored, not misread.
- The suggest-chapters results are unchanged on the existing fixtures (cropdetect only adds data).

**Docs.** None for people yet (no button). Decision **D-464** (how stretches are found and confirmed; applied from
D-133 and D-461): the 2-second minimum, the D-133 bar rule, bridging black pictures, the smallest-of-three refinement,
confirmation in a before-and-after sheet with "Keep as It Is" as the default, and that pressing Save writes the note even
when automatic `.meedyameta` files are off (as D-463).

**Proof.** The tests; one timing of the picture pass on the synthetic 60-second clip before and after the change.

**Stop rule.** If run edges on the synthetic clips are off by more than one picture after trying `reset=1` and
`reset=0` once each, stop and report; do not invent other thresholds. If the picture pass becomes more than 15% slower,
stop and report the measurement (the owner may accept it, or the pass may measure crop only on request).

### Stage 5: review, confirm and save

**Files.**
- New `src/apple/BlackBarsInVideoSheet.swift`: the review sheet.
- `src/apple/PropertiesView.swift`: a **Find Black Bars…** button in the Video section (shown when the file has a
  video track), which runs `--find-black-bars` with the progress view the chapter analysis uses
  (`AnalysisProgress.swift`) and then opens the sheet.
- `src/engine/remux_helper.py`: a worker command `--save-black-bars` that takes the ticked runs and calls
  `display_section.save(media_path, runs, {'detected'})`.

**The sheet (plain-English wording).**
- Title: **Black Bars in This Video**
- When nothing was found: "No stretches with black bars of 2 seconds or more were found." and one button, **Done**.
- One row per stretch: "0:00:00 to 0:01:35: black bars above and below (138 pixels each). 96% of pictures agree."
  with the picture before and after, both with their sizes, and a tick box **Save this stretch**, unticked.
- Under the list: "Saving notes these stretches in “Film.meedyameta” beside the video, so MeedyaSuite players can hide
  the bars. The video itself is not changed."
- Buttons: **Keep as It Is** (the default button, Return) and **Save Ticked Stretches** (disabled until something is
  ticked). Only this button writes.
- After saving: "Saved in “Film.meedyameta”. The video itself was not changed." On a refusal, the refusal's own
  sentence (for example the file is newer than this app understands, or two entries claim the video).

**Tests.**
- Engine: `--save-black-bars` writes the runs (confirmed true, source `detected`) into a temporary copy's sidecar;
  re-saving replaces overlapping detected runs and keeps read signals.
- Swift source-level check, like `tests/test_picture_bars.py`: only the Save Ticked Stretches action calls
  `--save-black-bars`; the default button is Keep as It Is; tick boxes start unticked. `swiftc` type-check.
- Guide coverage passes with the button and sheet names.

**Docs.** `docs/USER_GUIDE.md`, the stage 3 topic gains "Finding black bars": the button, what a stretch is (2
seconds or more), that nothing is saved unless ticked, where the note goes, that the video is never changed.
D-464 "Where". `docs/HANDOFF.md`.

**Proof.** Tests; the sheet compiles. Not clicked: listed on the tracker issue for clicking.

**Stop rule.** If the sheet needs more than the existing progress and picture views (for example a new video player
for scrubbing), stop and file it as an issue; this stage shows still pictures only. Editing a run's edges by hand is an
issue, not this stage.

### Stage 6: whole-film crop in the new file

**Files.**
- New `src/engine/display_write.py`.
- `src/engine/hdr_metadata.py`: `set_mp4_clap(path, crops_by_track_id)`, modelled on `set_mp4_hdr_boxes`
  (`_edit_path`, `_stsd_with_boxes`).
- `src/engine/remux_helper.py`: the inspection result gains a `display` member per file (has confirmed runs, whole-film
  crop or the reason there is none); the job runs the writer after the output is written and checked and after
  `matroska_keep.restore`, then re-reads. `matroska_keep.differences` must be told the crop is this job's own change, so
  the output is not reported as having lost or changed something.
- Swift: the per-file options and Batch Defaults gain one switch; the job struct gains `hide_bars_whole_film`; the queue
  row gains "Bars hidden (whole film)".

**Interface (`display_write.py`).**
- `whole_film_crop(record, stored, duration_ns) -> (crop, None) or (None, reason)`: exactly one confirmed run, covering
  at least 99% of the duration, and no other confirmed run. Reasons are the greyed texts below.
- `write_mkv_crop(output, crop, tools, run) -> None`: `mkvpropedit <output> --edit track:v1 --set pixel-crop-top=…`
  (all four), then re-read with `matroska_details`; raises `RuntimeError("… Nothing was saved.")` on a difference.
- `write_mp4_crop(output, track_id, crop, stored) -> None`: refuses when the track has more than one sample description
  (`picture_descriptions_in`, D-087, D-110) or already has a `clap`; writes one `clap` (width `w - left - right`,
  height `h - top - bottom`, offsets `(left - right)/2` and `(top - bottom)/2` as numerator over 2, `pasp` kept); re-reads
  with `properties_ours.mp4_entry_signals`; raises on a difference.

**Switch wording.** Label: **Hide the black bars for the whole film**. Hint: "Notes in the new file which part of the
picture to show. The picture is not changed. Players built on FFmpeg (such as VLC and mpv) follow it; Apple's players
ignore it. Only when the same bars run from start to end." Greyed reasons:
- "No confirmed black-bar stretch for this file. Use Find Black Bars… in Properties first."
- "The black bars change during this film, so they cannot be hidden for the whole film."
- "This file holds more than one picture shape, so a crop cannot be added." (MP4/MOV)
- "This video already says how to crop its picture." (source has `PixelCrop` or `clap`; kept, D-105)

**Tests** (`tests/test_display_write.py`).
- `whole_film_crop`: one run over 99.5% gives the crop; an intro-only run, two runs, and an unconfirmed run give the
  matching reasons.
- MKV output from a synthetic letterboxed clip: `PixelCrop` values as written; `ffprobe` with FFmpeg's default cropping
  reports the cropped size; packets unchanged (frame MD5 of the source and output video equal).
- MP4 and MOV output: one `clap` with the expected numbers; picture count unchanged; `tools/applecheck.swift` or
  `src/apple/apple_decode_check.swift` decodes every picture (skip without `swiftc`).
- Refusals: several descriptions; existing `clap`; a corrupted re-read (monkeypatch) leaves no output and says
  "Nothing was saved".
- Off by default: a job without the switch writes nothing.

**Docs.** Guide topic gains the switch and its limits; `### Video HDR` is not touched. **D-465** (whole film only;
MKV `PixelCrop` or one `clap` on a single-description MP4/MOV; refused for changing bars, several descriptions or an
existing crop; per-section `clap` stays ruled out by D-462).

**Proof.** Tests; one real film (scratch copy) remuxed to MKV with the switch, its `PixelCrop` read back, reported.

**Stop rule.** If writing `clap` with the box editor changes any byte of the file outside the sample description and
the box sizes it must update, stop; do not fall back to FFmpeg flags for MP4.

### Stage 7: Dolby Vision Level 5

**Files.**
- `src/engine/hdr_metadata.py`: `normalize_ops` reads `add_dolby_vision_level5` (true or false only) into
  `ops['level5']`; `ops_active`, `validate_ops`, `required_tools` (`dovi_tool`), `describe_ops`, `predicted_result` and
  `eligibility` (new action `dv-level5`) learn it; `transform_sample` uses the existing in-place RPU replacement for it
  (generalise the `to81` replace path into a "replace the one RPU" path used by both).
- `src/engine/remux_helper.py`: `edit_rpus_level5(split, layout, count, runs, frame_times, dovi_tool, folder, report,
  to81=False)`, beside `convert_rpus_to_81`; `stage_hdr_video` calls it when `ops['level5']` (alone, or in one editor
  call together with the 7 to 8.1 change). Runs come from the source's own `.meedyameta` confirmed runs
  (`display_section.usable`), read by the worker, not passed from Swift.
- Swift: one switch in the Video HDR part of a file's options and Batch Defaults; the job struct gains
  `add_dolby_vision_level5`; queue row "DV Level 5 (track 1)".

**How the edit is built.** RPUs are in decode order. Work out each picture's display position with
`hdr_metadata.presentation_ranks` from the staged packet times, decide per decode position whether its picture's time
falls in a run (and which), and compress consecutive decode positions with the same run into `"a-b"` ranges. The edit
JSON is `{"active_area": {"crop": false, "presets": [{"id": 0, all zero}, {"id": n, offsets of run n}], "edits":
{"all": 0, "a-b": n, …}}}`, plus `"mode": 2` when the 7 to 8.1 change is also chosen. After the editor: the unit count
must equal the picture count (`generated_rpu_nals`); `dovi_tool export -d level5=<file>` on the result must give, for
every decode position, exactly the offsets planned; `dovi_tool info --summary` must show the same profile as before (or 8
with the 7 to 8.1 change). Then the usual sample-by-sample check, then the output is re-read with `level5_runs` (stage 3)
and compared with the confirmed runs.

**Eligibility (greyed reasons).**
- "This video has no Dolby Vision. Level 5 is only added to video that already has it."
- "Choose Change Dolby Vision 7 to 8.1 as well, or leave this off." (profile 7 without the change)
- "Level 5 cannot be combined with adding or removing Dolby Vision." (v1; issue filed for "with generated Dolby Vision")
- "This video's Dolby Vision already says where the picture is." (any non-zero Level 5 in the source; kept, D-105)
- "No confirmed black-bar stretch for this file. Use Find Black Bars… in Properties first."
- "Needs the dovi_tool program, which was not found." (existing pattern)

**Switch wording.** Label: **Add Dolby Vision picture-area data (Level 5)**. Hint: "For video that already has Dolby
Vision. Tells Dolby Vision televisions where the picture is during each confirmed black-bar stretch, so some can fit it
to the screen. The picture is not re-encoded. Apple's players ignore it."

**Tests** (extend `tests/test_hdr_metadata.py`; new `tests/test_dv_level5.py`).
- Pure: ops validation (bool only, combinations refused); decode-order mapping with a B-frame pattern (a run edge
  between reordered pictures lands on the right pictures); range compression; edit JSON shape.
- Synthetic Dolby Vision 8.1 HEVC clip (x265 with `bframes=4`, dovi_tool generate and inject; skip when missing):
  Level 5 per picture equals the runs; every other RPU field unchanged (`dovi_tool export -d all` before and after,
  compared without Level 5); sample count and times unchanged; MKV and MP4 outputs; Apple decode check of every picture
  in the MP4 (skip without `swiftc`).
- Profile 7 to 8.1 with Level 5 in one call, if the existing profile 7 test fixture allows (reuse it); otherwise skip
  with a reason and file an issue.
- A wrong export (monkeypatched) saves nothing.

**Docs.** `### Video HDR` gains one paragraph on Level 5 (when offered, what it does, that it was tested on generated
clips only). **D-466** (Level 5 only in video that already has Dolby Vision; never adds Dolby Vision for it; not with
generate or strip in v1; profile 7 only together with the 8.1 change; source Level 5 kept).

**Proof.** Tests; a dry run on a real Dolby Vision film from a scratch copy, output read back with `dovi_tool export`,
reported. Not watched on a television (say so).

**Stop rule.** If dovi_tool refuses `mode` and `active_area` in one JSON, ship Level 5 alone and grey it with "Choose
either Level 5 or the 8.1 change in one run" (issue filed); do not chain two editor runs. If the Apple decode check fails
on any picture, stop: nothing in this stage lands.

### Stage 8: AFD for H.264 and HEVC

**Files.**
- New `src/engine/afd.py`.
- `src/engine/remux_helper.py`: `stage_afd_video(source, stream, analysis, runs, folder, tools, report)`, a separate
  staging step built from the same parts as `stage_hdr_video` (`hdr_copy_arguments`, `hdr_metadata.read_video_track`,
  `rewrite_mp4_samples`, a sample walk). The HDR path is not changed. When HDR changes are also chosen for an HEVC track,
  AFD runs second, on the HDR step's staged result (the staging-space check adds one more source size).
- Swift: one switch in a file's options and Batch Defaults; the job struct gains `add_afd`; queue row "AFD flags
  (track 1)".

**Interface (`afd.py`).**
- `nal_kind(codec, nal) -> int`: H.264 `nal[0] & 0x1F`, HEVC `(nal[0] >> 1) & 0x3F`.
- `sei_nal(codec, code) -> bytes`: one SEI NAL holding one "user data registered" message (payload type 4: `0xB5`,
  `0x0031`, `DTG1`, a byte `0x41` meaning active_format_flag set, then `0xF0 | code`), with emulation prevention
  (`hdr_metadata.escape_rbsp`) and the trailing bits; header `0x06` for H.264, `0x4E 0x01` for HEVC (prefix SEI).
- `has_afd(codec, nals) -> bool` (shares the parser written in stage 3).
- `insert(sample, length_size, codec, code) -> bytes`: inserts the SEI NAL immediately before the first picture-data
  (VCL) NAL of the sample, after any access unit delimiter, parameter sets and existing SEI. Refuses a sample that
  already holds AFD, or that has no picture data.
- `code_for_run(crop, stored, sar) -> int or None`: the shown part's aspect, compared with the coded frame's display
  aspect, within 3%: a centred 4:3 picture in a wider frame gives 9; a centred 16:9 picture in a 4:3 frame gives 10;
  14:9 gives 11; a letterbox wider than 16:9 gives 4. Anything else (off-centre, other shapes) gives None, and the run is
  skipped with a Run Log line naming its times.
- `codes_per_picture(frame_times, runs, stored, sar) -> list`: the run's code inside each usable run, 8 ("the whole
  frame") everywhere else, so every picture carries a flag and players never keep a stale one.

**Checks after writing.** The staged rewrite keeps the sample table, so every time stays. The sample walk proves that each
sample equals the old one plus exactly one AFD SEI NAL in the planned place. After the final mux, the output is re-read
with stage 3's `afd_codes` in full mode: one code per picture, equal to the plan, and the same picture count and
presentation times as the source (compare `ffprobe` packet times of source and output video). `ffprobe -show_frames` on
the first pictures shows "Active format description" side data. Any difference: nothing is saved.

**Eligibility (greyed reasons).**
- "Picture-shape flags can be added to H.264 and HEVC video only." (issue filed for MPEG-2 user data)
- "This video already carries picture-shape flags (AFD)." (kept, D-105)
- "No confirmed black-bar stretch for this file. Use Find Black Bars… in Properties first."
- "None of the confirmed stretches has a shape these flags can describe." (every run gave None)

**Switch wording.** Label: **Add picture-shape flags (AFD)**. Hint: "Writes an Active Format Description into the new
file's video for each confirmed black-bar stretch. Some televisions and broadcast equipment use it to fit the picture;
Apple's players and most apps ignore it. The picture is not re-encoded."

**Tests** (`tests/test_afd.py`).
- Pure: `sei_nal` bytes for both codecs against the scratch tool's known-good output; emulation prevention when a code
  creates `00 00 0x`; `insert` placement with AUD, SPS/PPS/VPS and existing SEI; refusal of a second AFD; code mapping
  for 1920x1080 (2.39:1 letterbox gives 4; 4:3 pillarbox gives 9), 720x576 with 16:11 SAR, off-centre gives None.
- Synthetic media (skip when an encoder is missing): H.264 and HEVC clips with B-frames and open GOPs, letterbox in the
  first 2 seconds; outputs MKV, MP4 and MOV. Per-picture codes equal the plan (4 for the bars, 8 after); picture count
  and every presentation time equal the source; Apple decode check of every picture in MP4/MOV (skip without `swiftc`);
  FFmpeg decodes every picture without error.
- HEVC with an HDR change and AFD in one job: both present in the output.
- A monkeypatched wrong re-read saves nothing; the source is byte-identical afterwards.

**Docs.** Guide topic gains the switch, what it does, that it was tested on generated clips and has not been seen on a
television. **D-467** (AFD for H.264 and HEVC only, on every picture: run codes inside confirmed stretches and 8
elsewhere; only shapes 4, 9, 10 and 11 are written; refused when the source has AFD; written through the MP4 staging
rewrite, never a raw-stream remux, because #618 measured a raw remux dropping 2 pictures).

**Proof.** Tests; one real H.264 film from a scratch copy, output re-read with `afd_codes`, picture count and times
compared, reported.

**Stop rule.** If any test output has a different picture count or any changed presentation time, stop: nothing in
this stage lands. If inserting before the first VCL NAL breaks Apple decoding on any fixture, stop and report the
fixture; do not try other placements in this stage.

## 5. User-facing wording, in one place

**New Setting** (on the existing Settings page that holds the `.meedyameta` options; off):
**Copy picture-area signals into the .meedyameta file**: "When the app writes a .meedyameta file, it also notes any
crop or picture-area signals found in the video (AFD, Dolby Vision Level 5, MP4 clean aperture, MKV crop), naming where
each came from. Reading them takes one extra pass over the video for AFD and Dolby Vision. Off by default."

**New button** (Properties, Video section): **Find Black Bars…**

**New sheet**: **Black Bars in This Video**, with **Save this stretch** tick boxes (unticked), **Keep as It Is**
(default) and **Save Ticked Stretches**.

**New switches** (a file's options and Batch Defaults; all off):
- **Hide the black bars for the whole film**: "Notes in the new file which part of the picture to show. The picture is
  not changed. Players built on FFmpeg (such as VLC and mpv) follow it; Apple's players ignore it. Only when the same
  bars run from start to end."
- **Add Dolby Vision picture-area data (Level 5)**: "For video that already has Dolby Vision. Tells Dolby Vision
  televisions where the picture is during each confirmed black-bar stretch, so some can fit it to the screen. The
  picture is not re-encoded. Apple's players ignore it."
- **Add picture-shape flags (AFD)**: "Writes an Active Format Description into the new file's video for each confirmed
  black-bar stretch. Some televisions and broadcast equipment use it to fit the picture; Apple's players and most apps
  ignore it. The picture is not re-encoded."

## 6. Issues to file, not build here (D-306, D-307)

File in the same action that each stage lands, each linking #618 and the decision. Nothing private (no paths, keys or
personal data) goes into another project's issues.

**MeedyaSuite-core** (github.com/MWBMPartners/MeedyaSuite-core, D-454; add to the reusable-parts list of core issue
#142; moving code needs a licence check and an owner decision, D-307):
1. Shared reader, checker and writer for `com.meedyasuite.display` (port of `display_section.py`), with the vectors.
2. Black-bar stretch finder (cropdetect parsing, run building, full-size refinement; `letterbox.py`).
3. AFD reader and writer for H.264 and HEVC SEI (`afd.py`, the stage 3 parser), later MPEG-2 user data.
4. Dolby Vision Level 5 edit builder with decode-order mapping (`edit_rpus_level5`).

**MeedyaSuite-specs**: add section 13.6 `com.meedyasuite.display`, its schema and vectors, as written here (the spec
here is the working copy until specs holds it).

**Sibling projects** (D-306):
- MeedyaPlayer: a "fit the active picture" option that reads the display section (confirmed runs first, then
  signals; nothing when the stored size differs) and changes the zoom smoothly at run edges. This is the main way the
  owner's goal reaches the screen.
- MeedyaConverter: keep or write back AFD and Level 5 through a transcode (D-105); carry the display section, moving
  times after a trim and dropping it when the picture size changes.
- MeedyaManager and NetPLAYERapp: show the notes; NetPLAYERapp applies the crop when it plays.

**This repository, follow-ups** (one issue each): MPEG-2 AFD and bar data; carrying notes into joins; notes for second
video tracks; editing a stretch's edges by hand; Level 5 together with generated Dolby Vision; unconfirmed detections in
the analysis block; clicking through the new sheet and switches; watching the results on a Dolby Vision television,
QuickTime Player, Apple TV, VLC, mpv, Plex and Infuse (the #618 "not verified" list).

## 7. After the last stage

- One Opus review of the whole branch (reviews stay on Opus). Fix serious findings only; smaller ones become issues
  (STOP RULES).
- The build that ships this raises the minor version (D-004) and takes the next build number, which never resets (A18).
  Build approval and channels follow D-134, D-175 and D-303; this plan does not build or publish.
- When the work lands, give this plan one terminal line ("shipped in <commit>") and move it to `docs/plans/history/`.
