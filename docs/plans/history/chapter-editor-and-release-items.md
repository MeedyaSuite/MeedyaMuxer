# Plan: web-optimised files, FDK AAC on the user's Mac, the Qt inside MKVToolNix, and a chapter editor

**Terminal status (3 December 2026): shipped. Built on `feature/audio-formats` and released as the pre-release v0.21.0 build 68 (source commit `a195d77`, D-116 to D-122, D-134); what is still open (the click-through #253 and the deferrals #230 to #265) is in the tracker, not here.**


Written 2 December 2026 on Opus at high effort, as a plan only. Nothing here is built yet. Branch `feature/audio-formats`, HEAD `f719fa6` (build 66, v0.20.0, notarised, not reviewed). This plan is for any model or tool. It names files, issue numbers and commits, never line numbers, except where a line number shows where a fact was read on that date.

The owner asked for five things on 2 December 2026:

1. web-optimised ("fast start") MP4 and MOV as the default;
2. the FDK AAC encoder, which the notarised build lacks, offered to users;
3. Qt 6.11.3 inside the bundled MKVToolNix (#199);
4. a chapter editor like MKVToolNix GUI's;
5. what to change in the handoff and run plan.

This file holds the facts, the design, the work packages and the issue texts. The lead files the issues.

Read first: `docs/HANDOFF.md`, `docs/plans/resume-guide.md`, `docs/plans/run-plan.md` (sections 1 and 7), `docs/decisions/README.md`.

---

## 0. Words used here

- **Index (`moov`)**: the part of an MP4 or MOV file that says where every picture and sound packet is. **Media data (`mdat`)**: the packets themselves.
- **Fast start / web-optimised**: the index comes before the media data. A player reading over a network can then start at once, without first fetching the end of the file.
- **Reserve**: a `free` box right after the index. It is empty space that lets a later edit grow the index without moving the media data.
- **Clone**: a copy that the Apple file system (APFS) makes instantly, sharing the same disk blocks until one copy changes. It is made with `cp -c`. Other file systems (exFAT, FAT32, Mac OS Extended, network shares) cannot clone; there a copy costs the file's full size.
- **Chapter set (edition)**: one complete list of chapters. An MKV file may hold several, one marked default.
- **Ordered chapters / segment links**: an MKV chapter set that tells the player to play parts of the file, or of other files, in a stated order. It is a playlist, not a list of bookmarks.
- **Loss item**: one line in the list of details an output cannot keep, with its severity (D-113, `src/loss_items.py`).

---

## 1. Facts established (with sources)

### 1.1 Fast start today

From a read of the code at `f719fa6` (`src/remux_helper.py`, `src/library_metadata.py`, `src/mp4_edits.py` and others). Line numbers are as read on that date.

- `library_metadata.movie_layout(path)` reads the top-level boxes and returns `fast_start` when the index is before the first media data. It raises an error for fragmented files and for files with two indexes.
- `qt-faststart` is **not bundled**. It is found next to the user's Homebrew FFmpeg, and `tool('qt-faststart')` raises an error when it is missing. On this Mac it is in `/opt/homebrew/opt/ffmpeg/bin` (checked 2 December 2026). `BuildApp.command` bundles only `ffmpeg-fdk` in local builds; release builds bundle no FFmpeg.
- There is no fast-start setting. The only choice is a dialog in the library-package flow: "Make this file web optimised?", with the buttons **Keep Layout** and **Fast Start**.
- There is no free-space check for a fast-start rewrite. Each rewrite writes a second full copy.

Output paths, and whether the finished file has its index at the front:

| Path | Index at the front? |
|---|---|
| Remux to MP4/MOV (`remux`), no later index edits | Yes: FFmpeg `-movflags +faststart` |
| Remux with later index edits (fallback links, characteristics, track metadata, stereo, sound start edits, Dolby Vision, covers, hidden pictures) | Yes: written at the end, edited, then `qt-faststart` in `finish_mp4_fallbacks`, checked |
| Regional languages put back (`put_back_regional_languages`) | Yes: `qt-faststart`, checked |
| Positioned subtitles (`position_reviewed_subtitles`) | Yes: `qt-faststart`, checked |
| Captions attached inside a remux (`finish_caption_faststart`) | Yes, checked |
| **Standalone "Save video with captions"** (`caption_attachment_ui` → `attach_caption_files`) | **No**: the index is written at the end |
| **Plain copy** (`copy_plain`, `src/plain_copy.py`: plain copies, programme splits, splices) | **No**: FFmpeg runs without `+faststart` |
| **Audio export to M4A** (`export_audio`, `src/audio_export.py`) | **No** |
| **Apple spatial audio, APAC and spatial video copies** (`AppleAudioCopy.swift`, AVAssetWriter; `shouldOptimizeForNetworkUse` is never set) | **No** (a MOV-to-MOV copy keeps the source's layout) |
| Library package (`library_metadata.package`) from the queue | Yes for MP4/MOV |
| Library package from the library dialog | Only if **Fast Start** was chosen, the FLAC removal ran, or the source was already fast start |
| Metadata tab **Save Changes** (`save_metadata_editor`) | Keeps the source's layout: a fast-start source stays fast start, and the reverse |
| Title-only edit in place (`edit_mp4_titles`) | Keeps the layout; falls back to a full remux if there is no room |
| MP4/MOV joins (`write_join_edits`, then the remux path) | Keeps the layout of its input, which the remux made fast start |
| Picture-shape rewrite, recording-details write-back | Keep the layout |

The in-place index writers (`write_mp4_tags`, `write_mp4_covers`, `set_mp4_hdr_boxes` and others) **require** the index at the end. So any new fast-start step must run last, after them.

Tests:

- Only `tests/test_review_173.py` (`test_3_a_regional_language_keeps_the_index_at_the_front`) checks that the index is at the front.
- No test checks the plain `+faststart` branch, plain copies, audio exports, captions, positioned subtitles or the Apple copies.

FFmpeg's MP4 muxer has the options `faststart` (a second pass that moves the index to the front), `moov_size` (reserve room at the start) and `disable_chpl` (no Nero chapter box). This was read from `ffmpeg -h muxer=mp4` with Homebrew FFmpeg 9.1 on 2 December 2026.

### 1.2 MKV "streaming ready"

Measured on 2 December 2026 on generated 4-second clips with `mkvinfo`:

- FFmpeg's MKV output (the final writer for remuxes and plain copies) puts a seek head at the start that points to the **Cues** (the MKV index), and puts the Cues at the **end**.
- With `-reserve_index_space 50000`, FFmpeg puts the Cues at the front.
- `mkvmerge` (joins) also puts the Cues at the end, with a seek head at the start pointing to them. It leaves about 4 KB of empty space after the seek head, which `mkvpropedit` can use for later edits.
- Nothing in `src/` passes any Cues option, and no test checks the Cues.

For MKV, "streaming ready" therefore means: a seek head at the start names the Cues, and the Cues exist for the video. Players reading over HTTP fetch the Cues with one range request. Every MKV output already has this. Moving the Cues to the front would work only for files FFmpeg writes, and it needs a size guessed in advance.

### 1.3 FDK AAC

**Why the notarised build has none.** `BuildApp.command` says "Local builds can reuse a private FDK build. Release archives use external FFmpeg." The README's release section says "The archive excludes the local FDK-enabled FFmpeg binary" and links FFmpeg's legal page. The release check in run-plan section 7 confirms the encoder is absent. D-095 calls this "the FDK exclusion … unchanged". **No decision record states the reason.** The facts behind it:

- FDK AAC's licence is not an open-source licence Homebrew accepts. Its `fdk-aac` formula reads: "Disabled because it does not meet the license policy! It was disabled on 2026-09-13" (`brew info fdk-aac`, 2 December 2026).
- FFmpeg's documentation (https://ffmpeg.org/general.html, section on external libraries) says "The license of the Fraunhofer AAC library is incompatible with the GPL". A GPL build needs `--enable-nonfree`. Our own `src/build_fdk_ffmpeg.zsh` builds an LGPL FFmpeg (`--disable-gpl`) with FDK statically linked, plus zlib, AudioToolbox and VideoToolbox.
- The homebrew-ffmpeg maintainer says FDK-AAC is patent-encumbered (https://github.com/homebrew-ffmpeg/homebrew-ffmpeg/issues/231).

**What Homebrew offers today (2 December 2026):**

- homebrew-core `ffmpeg` and `ffmpeg-full` (both 9.1) do not include libfdk_aac. Their formulas contain no "fdk" or "nonfree".
- The standalone `fdk-aac` formula is disabled (above), so it cannot be installed.
- The third-party tap `homebrew-ffmpeg/ffmpeg` is maintained (last commit 25 November 2026, FFmpeg 9.1). It **no longer has an FDK option**. Issue #231, closed as completed, says `--with-fdk-aac` fails because the `fdk-aac` formula was removed from homebrew-core, that the tap will remove it too, and that users who need FDK must compile it themselves.
- No other maintained tap was found. Only the homebrew-ffmpeg issues were searched.

**Conclusion:** no Homebrew route installs an FFmpeg with FDK AAC. Homebrew can supply only the **build tools**. The FDK and FFmpeg source code must be downloaded and compiled on the user's Mac, which is what the README's "Build the optional Fraunhofer FDK AAC encoder" section already describes by hand (`brew install pkgconf autoconf automake libtool`, then `src/build_fdk_ffmpeg.zsh`).

**What the app does today:**

- The worker's `fdk_ffmpeg()` looks for `Contents/MacOS/ffmpeg-fdk`, then a local build in the repository's `build/` folder, then the user's own `ffmpeg`.
- `available_aac_encoder` tries the preferred encoder with an encoder-description check and a short stereo encode, then falls back to Apple AudioToolbox AAC and logs the fallback.
- Settings → Audio shows "Fraunhofer FDK AAC (Default)", even in a release build that cannot use it.
- The dependency check (`--setup-tools`, PROJECT_PLAN "First-run tool setup") offers `ffmpeg-full`, MKVToolNix, MediaInfo and Homebrew (with **Install in Background** or **Open Terminal**). It asks before every install (`offer_homebrew`, `install_brew_formula`, `setup_mkvtoolnix`).
- The release already runs programs it did not sign: the user's Homebrew FFmpeg, from the hardened-runtime app. A program built by the user is the same case.

### 1.4 Qt inside the bundled MKVToolNix (#199)

- **Where it comes from:** the official MKVToolNix app for macOS (https://mkvtoolnix.download/), not Homebrew. `BuildApp.command` reads `/Applications/MKVToolNix.app/Contents/MacOS`, or the folder named by `MEEDYA_MKVTOOLNIX_BUILD`. It checks the version pin (`third_party/mkvtoolnix/VERSION` = 103.0), the signer team (`TEAM_ID` = H4MM26UAYB, D-106) and the checksums (`SHA256SUMS`). It then copies `mkvmerge`, `mkvpropedit`, `mkvextract` and `libs/libQt6Core.6.11.1.dylib` (renamed `libQt6Core.6.dylib`), and re-signs them (D-095). The copy in `/Applications` on this Mac came from the Homebrew cask `mkvtoolnix-app` (103.0-1; 104.0-1 is available).
- **What the CLI tools link:** `otool -L` on the official 103.0 `mkvmerge` shows only macOS frameworks and `@executable_path/libs/libQt6Core.6.dylib` (6.11.1). The build already refuses any other library.
- **Is 6.11.3 released?** Yes, on 26 October 2026 (https://download.qt.io/official_releases/qt/6.11/). Qt 6.11.2 came out on 18 August 2026, 6.12.0 on 30 September 2026 and 6.12.1 on 23 November 2026.
- **The three advisories in `docs/plans/security-scan-report.md`.** All are real; two were described slightly wrongly:
  - CVE-2026-107157, `QCborValue::fromCbor()`: affects up to 6.11.1, fixed in 6.11.2.
  - CVE-2026-101201, `QJsonDocument`/`QBinaryJson` (Qt 5 compatibility): affects up to 6.11.2, fixed in **6.11.3**.
  - CVE-2026-78253, `QXmlStreamReader::readElementText()`: affects up to 6.11.1, fixed in 6.11.2.
  - Also relevant: CVE-2026-16762 (`QXmlStreamReader` CPU exhaustion, rated 8.7), fixed in 6.11.2.
  - Sources: https://www.qt.io/blog/security-advisory-cve-2026-107157, https://www.qt.io/blog/security-advisory-cve-2026-101201, https://www.qt.io/blog/cve-2026-16762, https://wiki.qt.io/List_of_known_vulnerabilities_in_Qt_products.
- **Which Qt each MKVToolNix release uses.** MKVToolNix's macOS build settings set `QTVER=6.11.1` for 103.0 and `QTVER=6.11.2` for **104.0** (released 22 November 2026). Sources: https://codeberg.org/mbunkus/mkvtoolnix/raw/tag/release-104.0/packaging/macos/config.sh and the release-103.0 file. The 104.0 DMG itself has not yet been inspected. **No MKVToolNix release is built with 6.11.3**, and Homebrew's `qtbase` is 6.12.1.
- **Whether the tools can reach the faulty Qt code.**
  - MKVToolNix reads XML with pugixml (`src/common/xml/xml.h`) and JSON with nlohmann-json (`src/common/json.h`). A search of the 104.0 source found no use of `QXmlStream`, `QJson`, `QCbor` or `QDomDocument`.
  - **Measured on this Mac:** `nm -u` on the official 103.0 `mkvmerge`, `mkvpropedit` and `mkvextract` lists 75 imported Qt symbols (strings, dates, byte arrays and similar) and **none** from QJson, QCbor, QXml, QDom or QBinaryJson.
  - So none of the three advisories, nor CVE-2026-16762, can be reached through the bundled tools.
  - **Limit of the build check (D-118):** `tools/audit-checks/check_mkvtoolnix_qt_imports.py` covers direct imports only. It lists the Qt symbols each of the three programs imports itself. Code reached through another library that the programs load is not seen by it. Added 3 December 2026 as a note; the decision file is unchanged.

### 1.5 Chapters today

- **Joins and remuxes keep chapters** (D-010, D-013, D-019, D-058). For MP4 and MOV:
  - only the top level of the main chapter set is kept, after the person is told (D-014);
  - a gap between chapters is closed and logged (D-056, D-057);
  - a late first chapter moves to 0 and is logged (D-090, D-091);
  - a chapter that runs past the next one's start stops the job (#126).
- **Ordered chapters and linked chapters** are refused for joins (D-013, `unjoinable_chapters`) and kept unchanged by MKV-to-MKV remuxes (D-058).
- **Matroska reading and writing:**
  - `read_matroska_chapters` runs `mkvextract chapters -` and reads the XML through `safe_xml`.
  - `write_matroska_chapters` runs `mkvpropedit --chapters` and checks names, languages, UIDs and flags with `chapter_text_values`.
  - `left_out_of_plain_list` names what a plain list cannot hold; `plain_chapter_document` makes that plain list.
- **MP4 and MOV writing:**
  - Chapters reach MP4 and MOV only through FFmpeg (`-map_chapters`, or an `ffmetadata` file via `write_chapter_metadata`).
  - FFmpeg writes a Nero `chpl` box (at most 255 chapters) and a QuickTime chapter text track that the other tracks reference with `chap`. It writes **one** chapter track, so **one** language. Sources: FFmpeg `libavformat/movenc.c`; Apple's "Chapter lists" page (https://developer.apple.com/documentation/quicktime-file-format/chapter_lists.md).
  - `mp4_edits.apply_edits` re-times `chpl` and chapter text tracks inside join edits.
  - `tests/apple_check.py` can read chapters with Apple's reader.
- **mkvpropedit** "add[s] or replace[s] chapters", and "existing chapters are always fully replaced" (https://mkvtoolnix.download/doc/mkvpropedit.html). It edits the file in place, using empty (`EbmlVoid`) space where it can (`src/common/kax_analyzer.cpp`).
- **mkvmerge imports** OGM simple chapter files, Matroska chapter XML, CUE sheets for audio, and chapters from MP4, Ogg, Blu-ray and DVD (https://mkvtoolnix.download/doc/mkvmerge.html, "Chapters").
- **MKVToolNix GUI's chapter editor** handles edition flags (ordered, hidden, default), `ChapterSegmentUID`, `ChapterSegmentEditionUID`, nesting and `ChapLanguageIETF` (`src/mkvtoolnix-gui/chapter_editor/`).
- **The joiner's player** (`src/TrimPlayer.swift`):
  - `ClipTimeline` reads the video packet table with FFprobe, and `TrimModel` decodes pictures and the first sound track with FFmpeg. Both are separate from the joining view, so another view can reuse them without changing them.
  - Keys: Space, the arrows (one frame; Shift for ten; Option for one second; up and down for keyframes), Home and End, I and O.
  - Times are shown to the millisecond (`ClipTimeline.label`).
  - It refuses files without video: "This clip has no video pictures to show."
- **Open issues that touch chapters:** #14, #37, #41, #101, #126, #127, #128.

---

## 2. Settled from recorded decisions and the owner's principles (not asked)

Each line names its source. The decision files are written in the package that applies them. D-115 is already reserved by `docs/plans/ux-design-217-219.md`, so new numbers start at D-116.

1. **D-116, MP4 and MOV are web-optimised by default.** Source: the owner's request, plus the principles "never lose the only good copy" and "when unsure, change nothing and report".
   - Every **new** MP4, M4A or MOV file the app writes has its index at the front, followed by a reserve of free space (256 KB for files with video, 16 KB for sound-only files).
   - The setting **Make MP4 and MOV files web-optimised** in Settings → Remuxing is on by default and can be turned off. When it is off, the app no longer runs the fast-start step: new files keep whatever layout the writer produced, usually the index at the end.
   - **Edits of an existing file** (Metadata **Save Changes**, title edits, chapter edits) keep a fast-start file fast start and leave other layouts unchanged. Changing the layout of an existing file is a full rewrite the person did not ask for.
   - If the volume lacks room for the rewrite, the verified file is saved with its index at the end, and the Run Log says why ("Not web-optimised: needs 41.2 GB free, 12.0 GB free"). The job does not fail for this.
   - The library dialog's **Keep Layout** / **Fast Start** question goes; the setting decides.
   - MKV: no setting. Tests check that the seek head names the Cues.
2. **One fast-start writer of our own replaces `qt-faststart`.** Source: D-080's "write it back where the format can hold it", applied to the reserve; and the rule that the release must not depend on an unbundled tool for a default behaviour.
   - `qt-faststart` is not bundled, so missing it fails a release job.
   - It cannot leave the reserve that in-place chapter edits need.
   - `src/mp4_edits.py` already has the offset-shifting code it would use.
3. **The release never contains FDK AAC** (existing practice, now to be recorded with its reason in D-117 once owner question Q2 is answered). The app may offer to **build** it on the user's Mac, only after the user agrees each time (section 4).
4. **The MKVToolNix signer rule D-106 stands.** It already rules out swapping in a Qt Core that the MKVToolNix team did not sign, and rebuilding the tools ourselves. Changing that is owner question Q1.
5. **Chapter edits never write into the only copy of a file.** Source: "never lose the only good copy".
   - Edits go to a staged copy in a hidden folder beside the file. That copy is a clone on APFS (no extra space) and a full copy elsewhere.
   - The copy is checked, then replaces the original with an atomic rename, through the existing **Save Changes** route (`trash_original_and_publish`). The original goes to the Trash after the person agrees.
   - If a full copy is needed and there is not enough room, the edit is refused with the amounts shown. It never falls back to editing in place.
6. **Chapter sets that are playlists (ordered chapters, segment links, chapter commands) are kept exactly but cannot be edited** in this version; the editor says so plainly. Source: D-013, D-058 and "when unsure change nothing". Their editing becomes a tracker issue.
7. **What an output cannot hold becomes loss items (D-113), never a silent drop.** For MP4, MOV, M4A, MP3, OGG and FLAC that means: other chapter sets, sub-chapters, other-language names (unless section 5.5's measurement allows them in MP4 and MOV), hidden or disabled chapters (left out, so players do not show what the person hid), chapter IDs, and an end that is earlier than the next start (D-056 still logs this rather than asking, D-057).
8. **Chapter times are exact.** The app sends the worker a **frame number** (or, for sound-only files, a time in milliseconds). The worker works out the exact time from the file's own packet timestamps as a fraction, never from a rounded display value.
9. **New parsers (OGM, Matroska XML, CUE, plain text) join the offline fuzzing set and stop with a plain `ValueError`** (D-092). XML is read only through `src/safe_xml.py`.
10. **Version:** the release with these features raises the minor version to 0.21.0 (D-004).

---

## 3. Item 1: web-optimised MP4 and MOV by default

### 3.1 Design

- New function `make_fast_start(source, target, reserve, update_progress=None)` in `src/mp4_edits.py`:
  - reads the top-level boxes;
  - refuses fragmented files, files with two indexes and compressed indexes (`cmov`) with a plain `ValueError`;
  - writes `ftyp` (and any other boxes that come before the media), then the new index with every chunk offset (`stco` or `co64`) moved by the index size plus the reserve, then the `free` reserve, then the media data copied in large blocks with progress;
  - changes `stco` to `co64` for any track whose new offsets would pass 4 GiB;
  - leaves an already fast-start file alone unless its reserve is smaller than asked for.
- **Check after every rewrite:**
  - `movie_layout(target)['fast_start']` is true and the reserve is there;
  - every track's list of (sample size, sample bytes digest) is unchanged, using the packet-hash helpers the copy checks already use;
  - the duration, track count and chapters are unchanged.
- **One call site per output path,** run last, after all index edits and just before the existing checks and publishing:
  - remux (both branches; FFmpeg's `+faststart` goes away so that a reserve is always left; the cost is the same single extra pass);
  - `finish_mp4_fallbacks`, `put_back_regional_languages`, `position_reviewed_subtitles`, `finish_caption_faststart` and the standalone caption save;
  - `copy_plain`, `export_audio`, the Apple copy paths, and `library_metadata.package` (when the setting is on).
  - `qt-faststart` calls are removed. `tool()` keeps the name for one release, in case a user script calls it.
- **Free space:**
  - the job-start estimate (the existing free-space checks) adds one file size when the setting is on;
  - just before the rewrite the real size is checked again: file size × 1.02 + 256 MB on the staging volume. If that is not met, the file is saved with the index at the end and the Run Log says so (section 2, item 1).
- **Time:** the rewrite reads and writes the whole file once. The package measures throughput on a generated 5 GB sparse file and writes the figure into the guide. Until then, the expectation (not measured) is under a minute per 50 GB on an internal SSD, and several minutes on a USB hard disk. Progress uses the existing `copy_with_progress` style.
- **The setting:** key `webOptimisedQuickTime`, default `true`, in Settings → Remuxing. The app passes it to the worker as `MEEDYA_WEB_OPTIMISED=1/0`, the same way the AAC settings travel. The worker reads it once per job.

### 3.2 Tests (new file `tests/test_fast_start_paths.py`)

- With generated clips (`tests/media_fixtures.py`), one test per path in section 1.1:
  - MKV to MP4 and MOV;
  - a remux that forces index edits (a cover picture);
  - a plain copy;
  - M4A export;
  - an MP4 join and a MOV join;
  - an audio companion;
  - standalone captions (skipped without GStreamer, as today);
  - a library package;
  - Metadata **Save Changes** on a fast-start source (stays fast start) and on a tail-index source (stays as it is);
  - a title edit;
  - the Apple copy (skipped when the Swift helper is not built).
- Each asserts `fast_start`, the reserve size, and unchanged packets. The same tests with the setting off assert that no fast-start step ran.
- `make_fast_start` unit tests:
  - a box-level fixture with `stco`;
  - one with `co64`;
  - one whose offsets cross 4 GiB. This uses an APFS sparse file of about 5 GB and runs only when `MEEDYA_LARGE_TESTS=1`; it is deleted at the end.
  - refusal of fragmented and two-index files;
  - the fuzz harness (D-092).
- MKV: for an FFmpeg-written output and a `mkvmerge` join, the seek head lists the Cues, and the Cues exist for the video track (read with the project's Matroska reader or `mkvinfo`).
- Release check (run-plan section 7): the smoke-test join from the extracted app is fast start.

---

## 4. Item 2: FDK AAC built on the user's Mac, with permission

### 4.1 What is installed, and where

- **Homebrew build tools**, only if missing: `pkgconf`, `autoconf`, `automake`, `libtool`. These are the README's list. The package confirms whether `nasm` is needed; the README does not list it, and the arm64 build has not needed it.
- **Apple's Command Line Tools**, if missing. The app can only start Apple's own installer (`xcode-select --install`), which asks the user itself.
- **Source code, downloaded over HTTPS and checked against SHA-256 values pinned in a new file `third_party/fdk-build/SOURCES`:**
  - FDK AAC 2.0.3 from https://github.com/mstorsjo/fdk-aac;
  - FFmpeg 9.1 from https://ffmpeg.org/releases/. The builder also checks FFmpeg's published signature when recording the pin.
- **The build:** the existing `src/build_fdk_ffmpeg.zsh`, unchanged except that it accepts an output folder that already exists. It runs in a temporary folder.
- **The result goes to** `~/Library/Application Support/MeedyaMuxer/Encoders/ffmpeg-fdk-<ffmpeg version>-<fdk version>/`:
  - `ffmpeg-fdk`;
  - `FDK Licenses/` (FFmpeg's LGPL text and FDK's `NOTICE`);
  - `build-record.json` (versions, SHA-256 of the sources and of the binary, date).
- Nothing is installed with administrator rights, nothing goes in `/usr/local` or `/Applications`, and nothing is sent anywhere.

### 4.2 How the worker finds and uses it

- `fdk_ffmpeg()` looks in this order:
  1. the bundled `Contents/MacOS/ffmpeg-fdk` (local builds);
  2. the newest folder under `~/Library/Application Support/MeedyaMuxer/Encoders/` whose `build-record.json` checksum matches its binary;
  3. the repository's local build;
  4. the user's own `ffmpeg`.
- `MEEDYA_FDK_FFMPEG` can name a path for tests.
- `available_aac_encoder` already checks the encoder description and makes a short stereo encode before using it, and falls back to Apple AAC with a Run Log line. That gate is kept, so a broken build is never used.
- The Run Log names which FDK binary was used and its versions.
- Settings → Audio:
  - shows "Fraunhofer FDK AAC (not set up)" when none is found;
  - adds **Set Up FDK AAC…** (or **Rebuild…** / **Remove…** when present);
  - adds a line naming the binary in use.

### 4.3 The prompt (exact wording)

The question is asked only when the person clicks **Set Up FDK AAC…** in Settings → Audio, or chooses it in **Set Up Tools…**. It is never asked during a job, and never installed without this prompt, each time.

> **Add the Fraunhofer FDK AAC encoder?**
>
> MeedyaMuxer makes AAC sound with Apple's encoder. Some people prefer the Fraunhofer FDK AAC encoder. Its licence does not let us include it in the app, but you can build it on this Mac for your own use.
>
> If you continue, MeedyaMuxer will:
> - install the build tools pkgconf, autoconf, automake and libtool with Homebrew, if they are missing;
> - download the source code of FDK AAC 2.0.3 and FFmpeg 9.1 and check it against fixed checksums;
> - build an FFmpeg program with FDK AAC into your Library folder. This takes about [measured] minutes and [measured] MB; the build files are removed afterwards.
>
> Nothing is sent anywhere, and nothing outside Homebrew and that folder is changed. The FDK AAC licence does not give you a licence to the AAC patents. Whether you need one depends on how you use the files you make.
>
> You can remove it at any time in Settings → Audio.
>
> [Not Now] [Build in Background]

The bracketed figures are filled in from the package's measurement.

- If Homebrew is missing, the existing `offer_homebrew` dialog follows (Install in Background, or Open Terminal).
- If the Command Line Tools are missing: "Apple's developer tools are needed. MeedyaMuxer will open Apple's installer; when it finishes, choose Set Up FDK AAC again." [Cancel] [Open Installer].
- Progress and each step go to the Run Log. The build can be stopped with **Stop**, which removes the temporary folder.

### 4.4 Failure, fallback, updates, removal

- **Any failure** (download, checksum, build, encoder check): the temporary folder is removed. Nothing is placed in the Encoders folder, and the Run Log gives the step and the tool's last lines. AAC continues with Apple's encoder.
- **A checksum that does not match** stops the build with "The downloaded source code is not the expected file. Nothing was built." There is no retry with another file.
- **Updates:** when a new app release changes the pinned versions, Settings → Audio says "A newer FDK AAC build is available" and offers **Rebuild…**, with the same prompt. The old binary stays in use until the new one passes its checks, and is then removed.
- **Remove…** asks: "Remove the FDK AAC encoder you built? AAC will use Apple's encoder." [Cancel] [Remove]. It deletes only the app's own `Encoders` folder. Homebrew's build tools stay, because other software may use them; the guide gives `brew uninstall pkgconf autoconf automake libtool` for anyone who wants them gone.

### 4.5 Licence caveats

- The user builds FDK on their own Mac; the app ships none of it. The pinned sources are the projects' own downloads, and the built binary carries both notices.
- The app's Settings and guide say plainly that FDK AAC's licence does not include a patent licence for AAC.
- Whether the app should **automate** this at all is a legal judgment for the owner (Q2). The recommendation is below.

---

## 5. Item 3: Qt 6.11.3 for MKVToolNix (#199)

**Finding:** no official MKVToolNix release ships Qt 6.11.3. Release 104.0 is built with 6.11.2 (by its build settings) and 103.0 with 6.11.1. Getting 6.11.3 into the app means rebuilding MKVToolNix ourselves, or swapping the Qt Core library. Both break D-106, because Qt Core would no longer be signed by the MKVToolNix team. Swapping only the library also risks a mismatch: the tools were built against a different Qt patch release, and nothing tests that combination.

**Measured:** the bundled tools import no QJson, QCbor, QXml or QDom symbols. So none of the advisories (CVE-2026-101201, the one 6.11.3 adds, included) can be reached through them.

**Recommendation** (pending the owner's answer to Q1):

- move the pin to the official **104.0** now (Qt 6.11.2, which fixes CVE-2026-107157, CVE-2026-78253 and CVE-2026-16762);
- add a build check that fails if the copied tools ever import those Qt classes;
- move to the first official MKVToolNix built with Qt 6.11.3 or later as soon as it exists, checking at every release step.

Package Q1 does this without changing anything in `/Applications`. It uses the official 104.0 DMG, mounted read-only from the scratch folder, through `MEEDYA_MKVTOOLNIX_BUILD`.

---

## 6. Item 4: the chapter editor

### 6.1 What it does

- **Two ways in:**
  - **Metadata tab → Chapters…** edits the chapters of the opened file **without a remux** (section 6.4).
  - **Remuxing row menu and Advanced Remux → Chapters…** sets the chapters the **new output** will carry. Joins keep their automatic chapter plan in this version. The joined file can be edited afterwards from Metadata; editing before the join is saved is a tracker issue.
- **Window layout,** modelled on MKVToolNix GUI's editor as in the owner's screenshot:
  - **Left:** a tree of chapter sets (editions) and chapters, with the columns Name, Start, End and Flags (Default, Hidden, Ordered for sets; Hidden, Disabled for chapters).
  - **Right:** details for the selected row.
    - For a chapter: Start and End (each with **Set from Player**, and typed `h:mm:ss.mmm`, or a frame number when the Joining unit is frames); Enabled; Hidden; UID (read-only, with **New UID**); Segment UID and Segment edition UID (read-only); and the **Names** table (Name, Language) with **+** and **−**.
    - For a set: Default, Hidden, Ordered (read-only), UID, and the set names where MKVToolNix supports them (section 6.6, C0).
  - **Bottom:** the player (section 6.3) and the list of problems (section 6.5).
- **Editions and nesting (D-120).** The person can create editions (several chapter lists in one file) and nested chapters (chapters inside chapters), as MKVToolNix's chapter editor does. Ordered, linked and command-carrying sets (D-119) stay read-only.
- **Right-click menu on the tree** (the actions come from the owner's MKVToolNix chapter editor screenshot, used as design ideas; the wording is ours):
  - **Add New Edition Before / After**;
  - **Add New Chapter Before / After**;
  - **Add New Sub-chapter Inside**;
  - **Generate Sub-chapters…**: automatic sub-chapters inside the selected chapter at a regular step (for example every 5 minutes) or as a stated number of equal parts, named from a pattern;
  - **Duplicate Selected Edition or Chapter** (with all its names and sub-chapters; new UIDs);
  - **Copy to Another File…**: copies the selected edition or chapter into the chapter list of another file open in the editor (the editor can hold several files, one per tab);
  - **Remove Selected Edition or Chapter**;
  - **Renumber Sub-chapters…**: enabled only when the selected chapter has sub-chapters; renames them by a pattern such as "Chapter {n}";
  - **Additional Modifications…** (bulk actions on the selection or the whole list): shift all times by an offset; multiply or stretch times (by a factor, or to fit a new length); set one language on all names; rename by a pattern; sort by start time;
  - **Expand All** and **Collapse All**.
  - Items that MP4 and MOV cannot hold are marked in the tree (a small badge: "left out of MP4 and MOV") on every edition after the first, on every nested chapter, on hidden or disabled chapters and on names in other languages (when C0 shows they are not kept), so the person sees the loss before saving, and the loss items in section 6.2 list them.
- **Other actions** (menu bar and buttons): **Add Chapter at Player Position** (N), **Add at Start**, **Add at End**, **Move Up / Move Down** (editions among editions, chapters among their siblings), **Import…**, **Export…**, **Save**, **Revert to File**.
- **Edition entry** shows its flags (Default; also Hidden and Ordered, Ordered read-only). **Chapter pane:** Start and End (each with **Set from Player**), Enabled and Hidden, UID, Segment UID and Segment edition UID (read-only), and the **Names** list (name and language, with add and remove).
- **Undo:** every change goes through the window's `UndoManager`, so Edit → Undo and Redo (⌘Z, ⇧⌘Z) work back to the file's own chapters. After **Save**, the earlier file is in the Trash, which is how the person goes back further.
- **Sorting:** chapters within one parent are kept in time order automatically. FFmpeg loses chapters stored out of order (#185, #197), so the editor never writes them out of order.

### 6.2 What each output format can hold

This is the expected table. Work package C0 measures each cell with FFmpeg 9.1 and MKVToolNix 104.0, and corrects the table before any interface work.

| Feature | MKV | WebM | MP4, M4A, MOV | MP3 | OGG, FLAC |
|---|---|---|---|---|---|
| Several chapter sets (editions) | yes | to measure | first edition only (D-120) | first edition only | first edition only |
| Sub-chapters (nested) | yes | to measure | top level of the first edition only (D-120) | top level only | top level only |
| Own end time (gaps) | yes | yes | no: ends at next start (D-056) | yes (ID3 `CHAP`) | no |
| First chapter later than 0 | yes | yes | no: moved to 0 (D-090) | to measure | to measure |
| Names in several languages | yes | yes | one language, unless C0 shows Apple reads one chapter track per language | one | one |
| Hidden / disabled flags | yes | to measure | no: chapter left out | no: left out | no: left out |
| UIDs, segment links, ordered sets | yes | no | no | no | no |
| Number of chapters | no fixed limit | no fixed limit | text track: no limit; Nero `chpl`: 255 (then text track only, logged) | to measure | to measure |

Everything a target cannot hold is listed as a loss item before the save, with these new kinds in `src/loss_items.py`:

| Kind | Name shown | Severity |
|---|---|---|
| `chapter-sets` | other chapter sets (one item for each edition left out, named) | affects playback |
| `chapter-nesting` | sub-chapters (one item for each chapter whose sub-chapters are left out, with their number) | affects playback |
| `chapter-languages` | chapter names in other languages | cosmetic |
| `chapter-hidden` | hidden or disabled chapters | cosmetic |
| `chapter-ids` | chapter IDs | cosmetic |

Each item's wording follows `docs/plans/ux-design-217-219.md` section 1.3. A gap closed (D-056/D-057) and a first chapter moved (D-090) stay Run Log lines, not questions.

### 6.3 The player: frame-accurate and millisecond-accurate

- A new `ChapterPlayerView` reuses `TrimModel` and `ClipTimeline` unchanged, so joining is not touched. It has the same keys as the trim player, plus:
  - **I** sets the selected chapter's start to the shown frame;
  - **O** sets its end to the end of the shown frame;
  - **N** adds a chapter starting at the shown frame;
  - **G** goes to the selected chapter's start.
- Chapter starts appear as marks on the slider. Clicking a chapter in the tree moves the player there.
- **Sound-only files** (M4A, MP3, FLAC and others) need a sound timeline, because `ClipTimeline` refuses files without video. A `SoundTimeline` steps by 1 ms, 10 ms (Shift), 100 ms (Option) and 1 s (Option-Shift), plays from the position using the existing sound path, and shows no picture. AAC packets are about 21 ms long, so the time is kept exactly as chosen. The worker writes that time, rounded only to the output's own clock.
- What the app sends: `{"frame": N}` for video, `{"ms": T}` for sound-only. The worker turns N into the exact presentation time of frame N from its own probe (section 2, item 8). It sends back the time it will write, and the editor shows that.
- **Imported times that do not fall on a frame** are shown with "not on a frame" and a **Snap to Frame** button. They are never moved silently.

### 6.4 Saving without a full remux

**MKV and WebM:**

1. Check the file has not changed since it was opened (`file_revision`).
2. Make the staged copy in `.meedya-chapters-*` beside the file: a clone on APFS; a full copy elsewhere, after a space check of file size × 1.02 + 256 MB.
3. Run `mkvpropedit <copy> --chapters chapters.xml`. This replaces all chapters, writing into empty space or appending at the end and updating the seek head. No media is moved.
4. Check:
   - `mkvextract chapters` gives exactly the intended document (all fields, using `chapter_details`, with the known MKVToolNix additions allowed as `chapter_text_values` already allows);
   - the track list (`mkvmerge -J`) is unchanged;
   - every packet digest is unchanged (the copy-check helpers);
   - tags, attachments and other chapter sets are unchanged.
5. Publish through `trash_original_and_publish`: an atomic rename in the same folder, with the original going to the Trash after the person agrees. That is the same agreement **Save Changes** asks for today.

**MP4, M4A and MOV:**

1. Same revision check and staged copy as steps 1 and 2 above.
2. Read the index. Refuse fragmented files and files with two indexes (`movie_layout` already raises), with "This file is stored in pieces (fragmented); save a new copy from Remuxing to edit its chapters."
3. Build the new chapter data:
   - one text sample per chapter, in the exact sample layout FFmpeg writes (copied from an FFmpeg reference file, with the test comparing them);
   - new sample tables for the chapter track (`stts`, `stsz`, `stsc`, one chunk in `stco` or `co64`);
   - the durations of `mdhd` and `tkhd`, and the language;
   - a new Nero `chpl` inside `moov/udta` when there are 255 chapters or fewer; otherwise `chpl` is removed and the Run Log says so.
   - The existing chapter track keeps its track ID, so every `tref/chap` still points to it. A file without chapters gets a new chapter track (the next track ID from `mvhd`) and a `chap` reference from the first enabled video track, or the first sound track for sound-only files, as Apple's page requires.
   - Languages: per C0's measurement (the language decision, numbered after C0; D-120 is the editions decision).
4. Write the chapter samples as a new small `mdat` box **at the end** of the copy. The index still comes before all media data, so a fast-start file stays fast start.
5. Write the new index:
   - **Index at the front, and the new index fits in the old index plus the `free` space right after it:** write it over that space in the copy, and fill the rest with a new `free` box (0 bytes or at least 8, never 1 to 7). Nothing else moves. This is the cheap case, and it is why section 3 leaves a reserve.
   - **Index at the end:** write it at its old place and extend the file.
   - **Index at the front, and it does not fit:** run `make_fast_start` from the copy into a second staged file. That is a full rewrite: it needs the file's size in free space and the time of one copy. The space check happens before starting, and the Run Log says why a full rewrite was needed.
6. Overwrite the old chapter samples' bytes in the copy with zeros, so the old names do not linger in the file. They are no longer referenced.
7. Check:
   - every media packet's digest and time is unchanged;
   - FFprobe's chapter list equals the intended one (names exact; times within one tick of the chapter track's clock);
   - Apple's reader (`tests/apple_check.py`-style helper, in the app through the Swift decode helper where available) lists the same chapters;
   - `movie_layout` gives the same or a better layout;
   - every other track's index entries are unchanged byte for byte.
8. Publish as for MKV.

**MP3, OGG and FLAC:** the tags sit at the start of the file, so a chapter change means rewriting the file through FFmpeg (`-c copy -map_chapters`). It is a full copy of a sound file, usually small. It uses the same staging, check and publish steps. The editor says "Saving rewrites this file (no change to the sound)".

**Safety rules that apply to every format:**

- the original is never opened for writing;
- the staged copy lives in the same folder (so the final rename is atomic) and is removed on any failure or Stop;
- the space check happens before any writing;
- the original goes to the Trash only after the copy has passed every check, and only after the person agrees;
- on exFAT and FAT32 the placeholder caveat of D-086 applies and the guide says so;
- FAT32 cannot hold files over 4 GB, so a full copy there is refused with that reason.

**Chapters flowing into a new output** (Remuxing → Chapters…): the job carries the edited chapter document. The worker writes it in place of the source's chapters:

- MKV: `mkvpropedit` after the mux, which `write_matroska_chapters` already does;
- MP4 and MOV: the C4 writer for several languages, otherwise FFmpeg `ffmetadata`;
- others: FFmpeg `ffmetadata`.

The output check expects the edited list, not the source's. D-010's naming of chapterless stretches applies only to joins and is unchanged.

### 6.5 Checks shown while editing

Errors block **Save**; warnings do not. Each has a **Fix** button where one is safe.

| Check | Level | Fix offered |
|---|---|---|
| End is not after start | error | none |
| Start before 0, or after the end of the file | error | none |
| A chapter shorter than one frame (video) or 1 ms (sound-only) | error | none |
| Two chapters in the same parent start at the same time | error (FFmpeg loses one) | none |
| A chapter runs past the next one's start | error for MP4, MOV and M4A outputs (#126); warning for MKV | **End Where the Next Starts** |
| A sub-chapter that starts or ends outside its parent's times, or whose siblings overlap (D-120) | error (Matroska expects nested chapters inside their parent) | **Fit Inside Parent** |
| An edition left empty | error | **Remove Edition** |
| An edition or nested chapter in a file whose output is MP4, M4A or MOV | warning: listed as a loss item and marked in the tree | none |
| A chapter with no name | error | **Name It "Chapter NN"** |
| Two names in the same language on one chapter | error | none |
| A language not in the app's list | error | the language picker offers only valid codes |
| Two chapters with the same UID, or a UID of 0 | error | **New UID** |
| A time not on a frame (imported) | warning | **Snap to Frame** |
| More than 255 chapters for MP4 or MOV | warning (Nero list left out) | none |
| A deleted chapter had tags aimed at it (#101) | warning: the tags stay in the file, unused | none (tracker issue) |

### 6.6 Matroska specifics

- **Languages:** each name has an IETF BCP 47 tag (`ChapLanguageIETF`) chosen from the app's own list (`src/language-names.txt`). The ISO 639-2 code (`ChapLanguage`) is written beside it where one exists. This matches what `chapter_text_values` checks today.
- **UIDs:** new chapters and sets get random non-zero 64-bit UIDs that do not clash with any other in the file. Existing UIDs are kept.
- **Editions and sub-chapters (D-120):** fully supported in MKV, at any depth (the interface limit is 8 levels; the reason is shown, not hidden). Several editions are written as several `EditionEntry` elements, with exactly one marked default, and nested chapters as nested `ChapterAtom` elements, all in the Matroska chapter XML that `mkvpropedit --chapters` replaces in place on the staged copy (section 6.4). For a new Remuxing output, the same XML goes to `mkvmerge --chapters` or to `mkvpropedit` after the mux. Unique `ChapterUID` and `EditionUID` values are kept or made, and times inside a parent are checked before saving (section 6.5).
- **MP4, M4A and MOV (D-120):** only the first edition and only its top-level chapters are written. Each other edition and each group of nested chapters left out is a loss item shown before the save (section 6.2). Nothing is written in a changed form.
- **Ordered sets, segment links and chapter commands (`ChapProcess`):** shown, kept byte for byte, and the set is read-only with this message: "This chapter set plays parts of the file, or of other files, in a set order. The editor keeps it exactly as it is, but cannot change it yet." The other sets in the file stay editable. This follows D-013 and D-058, and an issue tracks full support.
- **Set names (`EditionDisplay`):** shown and edited only if C0 shows that `mkvpropedit` 104.0 writes them back intact. Otherwise they are kept unchanged and are read-only.

### 6.7 Import and export

- **Import:**
  - Matroska chapter XML (through `safe_xml`);
  - OGM simple format (`CHAPTER01=00:00:00.000` / `CHAPTER01NAME=…`, UTF-8, with or without a byte-order mark; other encodings refused with the reason);
  - CUE sheets (`TRACK`/`TITLE`/`INDEX 01 mm:ss:ff`, where ff is 1/75 s, shown as not on a frame for video);
  - plain lists of `h:mm:ss[.mmm] Name` lines (the form video sites use);
  - **From Another File…**, which reads a media file's chapters with `mkvextract` or FFprobe.
- Import either **replaces** or **adds as a new chapter set** (MKV). The person chooses, and Undo covers both.
- **Export:** Matroska XML (everything), OGM simple (main set, top level), and the plain list.
- All the new parsers sit in a new `src/chapters.py`, never run a program, are added to the offline fuzz set, and fail with a plain `ValueError` (D-092).

### 6.8 Accessibility

- Every tree row reads as one sentence to VoiceOver, for example "Chapter 3 of 12, Opening Titles, starts 0:01:02.500, ends 0:03:10.000, hidden".
- Every action is in the menu bar with its shortcut, not only on a button. The whole edit can be done by keyboard, and the tree, details, names table and player are in a predictable Tab order.
- Problems are shown with words and a symbol, not colour alone. The player's picture has a label, and its position slider names the frame and time.
- The VoiceOver pass is a human check (section 6.10).

### 6.9 The guide

New `## Chapter editor` topic in `docs/USER_GUIDE.md`. It uses only `##`, `###`, paragraphs and single-level lists. Sections:

- `### Opening the editor`
- `### Adding and moving chapters`
- `### Picking times with the player`
- `### Names in several languages`
- `### Chapter sets and sub-chapters`
- `### What each format keeps`
- `### Saving without remuxing`
- `### Importing and exporting`
- `### Checks before saving`

Also update:

- `## Joining` → `### Chapters`: point to the editor;
- `## Metadata`: the **Chapters…** button;
- `## Keyboard shortcuts`: I, O, N, G in the editor;
- `## Settings`: **Make MP4 and MOV files web-optimised**, and FDK AAC in Audio;
- `### Space and time`: the fast-start copy.

### 6.10 Test plan

**Worker tests** (generated clips only; real FFmpeg and MKVToolNix; new files `tests/test_chapters_model.py`, `tests/test_chapters_import.py`, `tests/test_chapters_save_mkv.py`, `tests/test_chapters_save_mp4.py`, `tests/test_chapters_into_outputs.py`):

- **Model:**
  - reading chapters from MKV (several sets, nesting, flags, several languages, ordered set), MP4 and MOV (text track and `chpl`), M4A, MP3, OGG and FLAC;
  - round trip to XML and back;
  - every check in section 6.5;
  - turning a frame number into an exact time on H.264 with B-frames, HEVC, a variable-frame-rate clip, and an MP4 with an edit list.
- **Import and export:**
  - each format, including a byte-order mark, CRLF line endings, a CUE with 75ths of a second, bad input refused, and fuzzing.
- **MKV save:**
  - add before, after, at the start and at the end; edit a time; add a second language; add a sub-chapter; add an edition; duplicate an edition and a chapter; generate sub-chapters; renumber sub-chapters; shift and stretch times; delete all chapters;
  - editions and nested chapters round-trip exactly (`mkvextract chapters` equals the intended XML), exactly one edition is default, nested times are inside their parent, and a sub-chapter outside its parent blocks the save;
  - the file's packets are unchanged, the chapters equal the intended ones, and tags and attachments are unchanged;
  - the original is in a test "Trash" folder (the existing test double);
  - an ordered set stays byte-identical while another set is edited.
- **MP4/MOV save:**
  - a front index with a reserve (cheap case: assert no media byte moved, by comparing the media region's digest);
  - a front index without a reserve (full rewrite, still fast start);
  - an index at the end;
  - a file with no chapters (new track and `chap` reference);
  - `stco` and `co64` files;
  - more than 255 chapters;
  - old chapter bytes zeroed;
  - Apple's reader lists the chapters (skipped where it is unavailable);
  - a fragmented file refused;
  - a simulated full disk refused before writing;
  - Stop during the save leaves the original untouched and no staged folder behind.
- **MP4/MOV first-edition rule (D-120):** a file with two editions and nested chapters saved to MP4 and MOV holds only the first edition's top-level chapters; one `chapter-sets` item for each omitted edition and one `chapter-nesting` item for each parent whose sub-chapters are omitted are listed; nothing nested or extra is written (read back with FFprobe).
- **Into outputs:**
  - an edited list into each output format;
  - loss items exactly as in section 6.2;
  - the output check expects the edited list.

**Only a person can check:**

- clicking through the editor, the tree, drag-free reordering and the names table;
- the VoiceOver pass;
- that QuickTime Player, the TV app, IINA and VLC show the edited chapters of an MP4, MOV and MKV;
- whether Apple's players switch chapter-name languages (if C0 enables several languages);
- that a web-optimised file starts at once from a web server in Safari;
- the FDK build on a Mac without Homebrew and without Command Line Tools;
- the notarised app running the user-built FDK FFmpeg.

---

## 7. Work packages, in order

General rules are those of run-plan section 1:

- one builder at a time;
- full tests plus the decision check before each commit;
- documentation in the same change;
- commit and push to `feature/audio-formats` marked "not yet reviewed";
- comment on the issues.

Tiers:

- builders: **Sonnet at medium effort**; **Haiku at medium** for documents only;
- measurement packages: Sonnet medium to gather, Opus high to decide;
- reviews: **Opus at high effort**, never weaker than the build.

All worker packages edit `src/remux_helper.py`, so they run one after another. The same applies to the Swift packages and `src/MacRemuxHelperApp.swift`.

These packages come **after** the queue already in HANDOFF "Next": the R9 re-check review, the R19-A and B6–B8 review, #215 and Auro-3D, and P3-B, P3-A, P1-B and P3-C. Exception: **Q1** is small and independent, and may run at any time.

| No. | Package | Tier | Files | Depends on | Opus review |
|---|---|---|---|---|---|
| Q1 | MKVToolNix pin to 104.0, plus the Qt symbol check | Sonnet medium | `third_party/mkvtoolnix/*`, `BuildApp.command`, `README.md`, `docs/plans/security-scan-report.md`, `tests/test_mkvtoolnix_bundle.py` | owner Q1 (recommendation can proceed) | short, with the release review |
| F1 | `make_fast_start` with reserve and co64 | Sonnet medium | `src/mp4_edits.py`, tests | none | **yes, on its own** (writes indexes) |
| F2 | Use it on every MP4/MOV path; the setting; space handling; remove `qt-faststart` and the library dialog | Sonnet medium | `src/remux_helper.py`, `src/library_metadata.py`, `src/AppleAudioCopy.swift` (no change needed if the fast-start step runs after it), `src/MacRemuxHelperApp.swift`, `tests/test_fast_start_paths.py` | F1 | yes, with F1's fixes |
| F3 | Guide, README (drop `qt-faststart` from the dependencies), D-116, PROJECT_PLAN section | Haiku medium | docs | F2 | no |
| K1 | FDK build flow in the worker: `--setup-fdk`, `--remove-fdk`, the pinned sources, build record, `fdk_ffmpeg()` search order | Sonnet medium | `src/remux_helper.py`, `src/build_fdk_ffmpeg.zsh`, `third_party/fdk-build/SOURCES`, tests (mocked downloads; one real build gated by `MEEDYA_FDK_BUILD_TEST=1`) | owner Q2 | yes (downloads and runs code) |
| K2 | Settings → Audio: status, Set Up, Rebuild and Remove; Set Up Tools entry; guide; README FDK section; D-117 | Sonnet medium, then Haiku for docs | Swift, docs | K1 | with K1 |
| C0 | Measurements: the format table in 6.2; several chapter-track languages in MP4/MOV read by AVFoundation (`availableChapterLocales`, `chapterMetadataGroups(bestMatchingPreferredLanguages:)`) and FFprobe; `mkvpropedit` chapter replace (bytes moved, file growth) on FFmpeg-made and mkvmerge-made files; `EditionDisplay` round trip | Sonnet medium to measure with throwaway scripts in the scratch folder; Opus high to decide | this plan (facts appended), the language decision | none | the decision is Opus's |
| C1 | `src/chapters.py`: model (editions with flags and UIDs, nested chapters to any depth, names in several languages; D-120), read from each format, XML in and out, checks, UIDs, frame to exact time; worker commands `--read-chapters` and `--check-chapters` (JSON) | Sonnet medium | `src/chapters.py`, `src/remux_helper.py`, tests | C0 | with C3 |
| C2 | Import and export parsers, plus fuzzing | Sonnet medium | `src/chapters.py`, `tests/test_fuzz_parsers.py`, tests | C1 | with C3 |
| C3 | MKV/WebM save without a remux (`--save-chapters`), writing editions and nested chapters as Matroska XML through `mkvpropedit` (D-120) | Sonnet medium | `src/remux_helper.py`, tests | C1 | **yes** (replaces files) |
| C4 | MP4/MOV/M4A save without a remux, as in 6.4: first edition, top level only (D-120) | Sonnet medium | `src/mp4_edits.py`, `src/remux_helper.py`, tests | C1, F1, C0 (language decision) | **yes, on its own** (writes indexes) |
| C5 | MP3/OGG/FLAC save (full rewrite); chapters into new outputs; the new loss kinds, with one item for each edition and each nested group left out of MP4, M4A and MOV (D-120) | Sonnet medium | `src/remux_helper.py`, `src/loss_items.py`, tests | C3, C4 | yes |
| C6 | Swift editor window, tree with the right-click menu of section 6.1 (add edition, add sub-chapter, generate, duplicate, copy to another file, renumber, bulk modifications, expand and collapse), loss badges, details, names table, checks list, Undo, Import/Export, Metadata and Remuxing entry points | Sonnet medium | new `src/ChapterEditor.swift`, `src/MacRemuxHelperApp.swift`, `BuildApp.command` (add the file to the `swiftc` lines) | C1–C5 contracts | yes |
| C7 | `ChapterPlayerView` (reuses `TrimModel`/`ClipTimeline`), `SoundTimeline` for sound-only files, slider marks, keys | Sonnet medium | `src/ChapterEditor.swift` (or `src/ChapterPlayer.swift`), not `TrimPlayer.swift` beyond making `TrimModel` members it needs non-private | C6 | with C6 |
| C8 | Guide topic, Settings and shortcut lines, README, PROJECT_PLAN section, the language decision file, issue comments | Haiku medium | docs | C7 | no |
| R-final | Whole-feature review of F, K and C together, plus the release-step checks in section 8 | Opus high | read-only | all | is the review |
| P42 | Release candidate v0.21.0 (next build number), by run-plan section 7 | Sonnet medium | `BuildApp.command` | R-final clean | Opus checks the record |

**Acceptance checks per package** (in addition to "all tests pass and the decision check passes"):

- **Q1:**
  - the build stops if any copied MKVToolNix program imports a symbol matching `QJson|QCbor|QXml|QDom|QBinaryJson` (`nm -u | c++filt`);
  - the 104.0 DMG's signer team is H4MM26UAYB (if not, stop and report);
  - `libQt6Core` is 6.11.2 (if not, record what it is);
  - `SHA256SUMS`, `VERSION` and `NOTICE.txt` (Qt version and source offer) are updated together;
  - #199 gets a comment with the facts in section 1.4.
- **F1:**
  - the output is fast start with the reserve;
  - the packet digests are equal;
  - `co64` appears when offsets pass 4 GiB (large test with `MEEDYA_LARGE_TESTS=1`);
  - fragmented and two-index files are refused;
  - the fuzz test passes.
- **F2:**
  - `tests/test_fast_start_paths.py` covers every row of section 1.1;
  - with the setting off, no fast-start step runs;
  - an edit of an existing file keeps its layout;
  - not enough space saves the file with the index at the end and the Run Log line.
- **K1:**
  - a checksum mismatch stops before building;
  - a failed build leaves no folder in `Encoders`;
  - the encoder check gates use;
  - `fdk_ffmpeg()` order is as in 4.2;
  - no `sudo` and no writes outside Homebrew and the app's folder (asserted with a mocked `subprocess`).
- **C0:**
  - each table cell in 6.2 is measured, or marked "not measurable here" with the reason;
  - A new decision (next free number after D-120) says yes or no to several languages in MP4/MOV, from the AVFoundation result.
- **C3 and C4:** every test in 6.10 for their format. The original file's bytes are unchanged until the final rename, checked by hashing it before and after a run stopped at each stage.
- **C6 and C7:**
  - Swift type-check and a normal `./BuildApp.command` build;
  - the JSON contract matches C1's (a contract test in Python reads a sample the Swift side writes, as the loss-notice tests already do);
  - no app launch by a model; the human checks in 6.10 go to the owner.

---

## 8. Changes to HANDOFF, run plan and other documents

Make these when the lead files the issues. HANDOFF is overwritten, so these are its new lines, not additions to its history.

**`docs/HANDOFF.md`:**

- Under **Next**, after the current items (4) and (5), add: "(6) Plan `docs/plans/chapter-editor-and-release-items.md`: Q1 (MKVToolNix 104.0, may run now), then F1–F3 (web-optimised MP4/MOV), K1–K2 (FDK build, after the owner's Q2), C0–C8 (chapter editor), R-final, then P42 (v0.21.0). Issues #A–#J (the numbers assigned when filed)."
- Under **Waits on the owner**, add: "Q1 Qt 6.11.3 is in no MKVToolNix release (keep D-106 and move to 104.0?); Q2 should the app build FDK AAC on users' Macs?"
- In the **Release candidate** line, change "bundled Qt Core is 6.11.1 (#199)" to "bundled Qt Core is 6.11.1 (#199; 104.0 brings 6.11.2, Q1)" once Q1 lands.

**`docs/plans/run-plan.md`:**

- Section 7, step 3: add "MKVToolNix is taken from the official DMG named by `MEEDYA_MKVTOOLNIX_BUILD` at the pinned version (104.0 after Q1)".
- Section 7, step 4 checks, add:
  - "the smoke-test MP4 is fast start (`movie_layout`)";
  - "the build log shows the Qt symbol check passed";
  - "the Qt Core version is recorded in the notarisation record file".
- Section 7, step 2: the version for the next candidate is 0.21.0 (D-004).
- At the end, under "Added after the plan was written", add one entry: "**Chapter editor and release items (2 December 2026).** Plan, packages and acceptance checks in `docs/plans/chapter-editor-and-release-items.md`; order as in its section 7; it follows the existing queue, except Q1."

**`docs/plans/resume-guide.md`,** "How to start", item 3: add "and `docs/plans/chapter-editor-and-release-items.md` for the next block of work".

**`docs/plans/security-scan-report.md`,** the Qt line: correct the version ranges (CVE-2026-107157 and CVE-2026-78253 are fixed in 6.11.2, and CVE-2026-101201 in 6.11.3), add CVE-2026-16762, and record the measured "no Qt JSON, CBOR or XML symbols imported" (in Q1).

**`README.md`:**

- the dependency list: drop `qt-faststart` (F3);
- the FDK section: point to **Set Up FDK AAC…** (K2);
- the MKVToolNix version: 104.0 (Q1).

**`docs/PROJECT_PLAN.md`:** a new last section per feature, as each package lands (F3, K2, C8).

**`docs/decisions/`:**

- D-116 (F3);
- D-117 (K2, after Q2);
- D-118 (Q1, after the owner's answer);
- D-119 (recorded 2 December 2026: the chapter editor's scope, read-only playlist sets, edits through a staged copy);
- D-120 (recorded 2 December 2026: editions and nested chapters are creatable; MP4 and MOV keep only the first edition's top-level chapters, each loss listed). The question of several chapter languages in MP4 and MOV, once planned as D-120, will take the next free number after C0 measures it.
- Each gets a README row, and `MINIMUM_ROWS` is raised.

---

## 9. Questions for the owner

Only these two. Everything else is settled in section 2 from recorded decisions and principles.

**Q1. Qt 6.11.3 inside MKVToolNix.**

- **Background:** the app carries three MKVToolNix programs and the Qt Core library they need. A recorded decision (D-106) says these must be exactly as signed by the MKVToolNix project, so that we never ship what we cannot vouch for. No official MKVToolNix release uses Qt 6.11.3: the newest, 104.0 (22 November 2026), uses 6.11.2.
- **Options:**
  - **(a)** Move to the official 104.0 now, and to the first official release with 6.11.3 or later when it appears. Qt 6.11.2 fixes two of the three listed faults plus a fourth. The remaining one (CVE-2026-101201) is in Qt's JSON reader, which these programs do not contain at all: measured, they import no JSON, CBOR or XML code from Qt.
  - **(b)** Build MKVToolNix ourselves against Qt 6.11.3. That reverses D-106, makes us responsible for a build of someone else's software, and adds a build chain to every release.
  - **(c)** Replace only the Qt Core file with a 6.11.3 one. That also reverses D-106, and mixes a library with programs built for a different Qt release, which nobody has tested.
- **Effect for users:** with (a), nothing they can notice, and no reachable fault remains. (b) and (c) add risk for no reachable benefit.
- **Recommendation: (a).**

**Q2. Should the app build the FDK AAC encoder on a user's Mac when they ask?**

- **Background:** FDK AAC is an AAC sound encoder some people prefer to Apple's. Its licence keeps it out of Homebrew (disabled on 13 September 2026) and out of our release. There is no longer any Homebrew package that installs it.
- **What it would do:** the only way to offer it now is for the app, after the person agrees each time, to download the FDK AAC and FFmpeg source code, check it, and compile it on their Mac (section 4.3 has the exact prompt). We would distribute nothing. The FDK licence does not include a licence to the AAC patents, and the prompt says so.
- **Options:**
  - **(a)** Build it on request, as in section 4.
  - **(b)** Only show the README's manual steps, with a **Copy Commands** button.
  - **(c)** Offer nothing; Apple's encoder only.
- **Effect for users:** (a) is one click and a few minutes; (b) needs Terminal; (c) removes the choice.
- **Recommendation: (a).** The person builds it for their own use, after a plain notice, and Apple's encoder stays the fallback. If you would rather take legal advice first, (b) is the safe interim, because it only shows public instructions.

---

## 10. Issue texts (for the lead to file)

**Issue numbers (filed 2 December 2026):** A = #225 (web-optimised MP4/MOV); B = #226 (FDK build, awaiting owner decision Q2); D = #227 (chapter editor); E = #228 (edit chapters without a full remux); F = #229 (chapter loss items); G = #230; H = #231; I = #232; J = #233 (deferrals); Q1 = #234 (Qt and MKVToolNix 104.0, awaiting owner decision). C is the comment on #199. Comments were posted on #199, #37, #41, #14, #126, #128 and #133.


Labels: `enhancement` plus a status label. Each body ends with "Plan: docs/plans/chapter-editor-and-release-items.md".

**A. Title:** Make MP4 and MOV files web-optimised by default (index at the front), with a setting to turn it off

**Body:** Today only some paths put the index (`moov`) before the media data. Plain copies, M4A exports, the standalone "Save video with captions", and the Apple spatial and APAC copies leave it at the end. The library dialog asks each time. `qt-faststart` is not bundled. There is no free-space check before the extra copy.

Plan:

- one fast-start writer of our own (`make_fast_start`, with a small reserve after the index for later edits, and 64-bit offsets past 4 GiB) used last on every MP4, M4A and MOV path;
- a setting **Make MP4 and MOV files web-optimised**, on by default;
- edits of an existing file keep its layout;
- not enough space saves the file with the index at the end and says so;
- a test for every output path;
- MKV is checked for a seek head that names the Cues (measured: FFmpeg and mkvmerge both write one).

Packages F1–F3, D-116. Opus review of F1 and F2.

**B. Title:** Offer to build the FDK AAC encoder on the user's Mac, with permission each time

**Body:** The notarised release has no FDK AAC (the release check confirms it). Homebrew disabled its `fdk-aac` formula on 13 September 2026 under its licence policy. The homebrew-ffmpeg tap dropped `--with-fdk-aac` (homebrew-ffmpeg #231). So no Homebrew package provides it now.

Plan:

- after the person agrees, install the Homebrew build tools if missing;
- download FDK AAC 2.0.3 and FFmpeg 9.1 source with pinned checksums;
- build with `src/build_fdk_ffmpeg.zsh` into `~/Library/Application Support/MeedyaMuxer/Encoders/`;
- use it only after the existing encoder check; fall back to Apple AAC otherwise;
- Remove and Rebuild in Settings → Audio.

Nothing is redistributed. Waits on owner question Q2. Packages K1–K2, D-117.

**C. (comment on #199, not a new issue):** "Facts, 2 December 2026:

- Qt 6.11.3 was released on 26 October 2026, but no MKVToolNix release uses it. 104.0 (22 November 2026) is built with 6.11.2 (packaging/macos/config.sh); 103.0 with 6.11.1.
- Corrected ranges: CVE-2026-107157 is fixed in 6.11.2; CVE-2026-78253 is fixed in 6.11.2; CVE-2026-101201 is fixed in 6.11.3. CVE-2026-16762 (XML, CPU exhaustion) is fixed in 6.11.2.
- MKVToolNix uses pugixml and nlohmann-json, not Qt's XML or JSON. `nm -u` on the bundled 103.0 tools shows no QJson, QCbor, QXml or QDom imports.
- Plan Q1: move the pin to the official 104.0, add a build check for those symbols, and move again when an official release uses 6.11.3 or later. Building or swapping Qt ourselves would reverse D-106 (owner question Q1)."

**D. Title:** Chapter editor: add, move and rename chapters, in several languages, with a frame-accurate player

**Body:** A chapter editor modelled on MKVToolNix GUI's:

- a tree of chapter sets and chapters (start, end, flags), and a details pane (start, end, Enabled, Hidden, UID, segment UIDs, names with languages);
- add before, after, at the start, at the end, or as a sub-chapter;
- a player reused from the joiner, where I and O set the selected chapter's start and end at the shown frame, and N adds a chapter there;
- a millisecond timeline for sound-only files;
- checks for order, overlap, end after start, minimum length, names and duplicates;
- Undo; VoiceOver; import and export of Matroska XML, OGM, CUE and plain lists.

Opened from Metadata (edit the file) and from Remuxing (chapters for the new output). Ordered and linked chapter sets are kept unchanged and are read-only (see issue G). Packages C0–C8, D-119, D-120.

**E. Title:** Edit chapters without a full remux (MKV with mkvpropedit; MP4 and MOV by rewriting only the index)

**Body:**

- **MKV:** `mkvpropedit --chapters` on a staged copy.
- **MP4 and MOV:** new chapter samples go in a small `mdat` at the end, and the index is rewritten in place when it fits the space reserved after it. Otherwise the file is rewritten once, still fast start.
- **Always:** the edit happens on a staged copy (an instant clone on APFS, a full copy elsewhere after a space check). It is checked (packets, chapters, Apple's reader), the copy replaces the original with an atomic rename, and the original goes to the Trash after agreement. The original is never written to.
- **MP3, OGG and FLAC** are rewritten whole.

Packages C3–C5. Opus review of C3 and C4 each.

**F. Title:** Chapters that a format cannot hold are listed as loss items before saving

**Body:** New loss kinds: other chapter sets, sub-chapters, chapter names in other languages, hidden or disabled chapters (left out), chapter IDs. They are used when edited chapters go to MP4, MOV, M4A, MP3, OGG, FLAC or WebM, and they extend D-014 into the D-113 list. Gap closing and first-chapter moves stay Run Log lines (D-056, D-057, D-090). Package C5. Related: #37, #41, #128.

**G. (deferral) Title:** Chapter editor: edit ordered chapter sets, segment links and chapter commands

**Body:** In the first version these sets are shown and kept byte for byte, but are read-only (D-013, D-058, D-119). Editing them needs a design for playlists across files. Status: not started.

**H. (deferral) Title:** Chapter editor: remove tags aimed at chapters that were deleted

**Body:** `mkvpropedit --chapters` leaves tags aimed at a removed chapter's UID in the file, unused. The editor warns about this. A clean-up should remove such tags after the person agrees. Related: #101.

**I. (deferral) Title:** Make an existing MP4 or MOV web-optimised from Metadata or Properties

**Body:** Edits of an existing file keep its layout (D-116), because changing it rewrites the whole file. Offer a separate action that does it, shows the time and space it needs, and saves through the usual staged copy.

**J. (deferral) Title:** Joining: edit the joined chapter list before saving

**Body:** Joins build their chapter list automatically (D-010, D-019). The editor works on the joined file afterwards, from Metadata. Offering it before the join saves needs the join plan's times, which change with exact starts.

**Comments on existing issues:**

- #37 and #41: the editor and C5 cover editing and carrying full chapter details.
- #14: the editor's **Name It** fix and the timestamp-title rename share the naming rule.
- #126: the overlap check offers **End Where the Next Starts**.
- #128: C5's output check covers changed chapter ends in audio outputs and plain copies.
- #133: K1 keeps `--enable-zlib`.

---

## 11. Package C0 results (measured 3 December 2026)

Tools: FFmpeg 9.0.2 and MKVToolNix 103.0 from Homebrew (the bundled 104.0 exists only in release builds); Apple's reader through a throwaway Swift script (AVFoundation); generated clips only, in a scratch folder. Section 6.2's table is corrected by this list; where the two differ, this section wins. Nothing here was run through a player.

**What FFmpeg writes when a Matroska file with two chapter sets, nested chapters, two names on one chapter, a hidden and a disabled chapter, a first chapter at 1 s and gaps is copied with `-map_chapters 0`:**

- **MP4, M4A, MOV:** only the default set, top level only. Of two names on one chapter, the **last** is taken (the French "Un", not the English "One"). The first chapter is moved to 0 and a gap is closed (as D-090 and D-056 say). Hidden and disabled flags are not written: those chapters are written as ordinary ones. So the worker's own writer must leave hidden and disabled chapters out (this plan, section 6.2), because FFmpeg will not.
- **WebM:** the same as FFmpeg's MKV copy: default set, top level, last name; first chapter keeps its time, ends kept; flags not written. `mkvpropedit` writes the full Matroska structure into a `.webm` as it does into `.mkv`, so the editor treats WebM like MKV (the WebM specification itself does not list chapters; players that follow it strictly may ignore them; tracked as an issue).
- **MP3:** ID3 `CHAP` frames; first chapter keeps its time (1.0 s), ends kept, gaps kept; one name; 300 chapters kept.
- **FLAC:** FFmpeg `-map_chapters` writes **no chapters at all**, without a message.
- **Ogg Opus:** FFmpeg writes Vorbis comments `CHAPTERnnn` and `CHAPTERnnnNAME`, but the **times were wrong** in the test (second chapter at 3.5 s instead of 2.5 s, third at 3.0 s, so out of order). So FFmpeg's own `-map_chapters` is not used for Ogg or FLAC. Writing the Vorbis comments ourselves with `-metadata CHAPTER001=00:00:01.000 -metadata CHAPTER001NAME=Un -map_chapters -1 -c copy` was exact for Opus; for FLAC the file holds the comments, but FFmpeg's reader loses the name of the last chapter (a reader fault, not a writer fault), so the worker reads Vorbis comments itself. Ogg Vorbis could not be tested (no `libvorbis` in this FFmpeg); it uses the same comments.
- **Nero `chpl` limit:** FFmpeg writes at most 255 chapters in `chpl` (count byte 0xff) and all 300 in the text track. It reads all 300 back.

**Several chapter languages in MP4 and MOV (the AVFoundation question):** Apple's reader lists one chapter language for each chapter text track, taking the language from `mdhd`, and returns each track's names separately. FFmpeg reads only the track named last in the `chap` reference. An `elng` box makes Apple's reader list a second locale for the same track, so it is not used. Decision D-121.

**`mkvpropedit --chapters` (replace):** on a file FFmpeg wrote (no spare space), 3 chapters grew the file by 241 bytes, 60 by 4 457 and 400 by 29 571: the chapters were appended at the end, and only the seek head and the segment size changed inside the old part (26 to 119 bytes in total). On a file `mkvmerge` wrote, 3 chapters grew it by 81 bytes (the spare space after the seek head was used); 60 and 400 chapters grew it like the FFmpeg case. No media was moved in any case. `--chapters ''` (an empty name) removed all chapters.

**`EditionDisplay`:** `mkvpropedit` 103.0 wrote an `EditionDisplay` (`EditionString`, `EditionLanguageIETF`) and `mkvextract` returned it intact, so edition names are editable in MKV. To be repeated against 104.0 when the build is next run.

**Chapter-language element names.** The Matroska chapter XML names are `ChapterString`, `ChapterLanguage` and `ChapLanguageIETF` (not `ChapLanguage`, which `mkvmerge` rejects).

**Not measurable here:** how QuickTime Player, the TV app, IINA and VLC show several languages (a person's check, section 6.10); Ogg Vorbis files.
