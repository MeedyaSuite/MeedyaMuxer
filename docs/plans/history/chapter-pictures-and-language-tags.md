# Plan: chapter pictures, and full language tags for chapters

**Terminal status (3 December 2026): shipped. Built and released in v0.21.0 build 68 (source commit `a195d77`, D-123 to D-128); open follow-ups are tracker issues (#275 click-through, #272 to #274, #276 to #279).**


Written 3 December 2026 by the planner (Opus, high effort) for two owner requests of the same day. Analysis and design.
**Built 3 December 2026** (all packages, not yet reviewed; owner answers Q-A1 = (a) and Q-B1 = (a); what was
measured and what changed while building is in section 11 and in D-123 to D-128 and `docs/plans/run-plan.md`).
Branch `feature/audio-formats`. Read with
[chapter-editor-and-release-items.md](chapter-editor-and-release-items.md) (sections 6 and 11) and decisions D-113,
D-114, D-119, D-120 and D-121.

- **Request A, chapter pictures:**
  - pictures for chapters in every format that can hold them;
  - the person's own picture instead of the first picture of the chapter;
  - in the editor's player, a button "Use this frame as the chapter picture";
  - a way to choose an image file for a chapter, and to remove it.
- **Request B, language tags:** the owner believes MKV chapter languages use IETF BCP 47 tags (at least two
  characters), and wants every language tag, with its region and script, kept wherever the output format can hold it.

---

## 0. Words used here

- **Chapter picture:** one still image that belongs to one chapter. Players that support it show it in the chapter list
  or while that chapter plays. It is not the file's cover art.
- **Image track:** inside an MP4, M4A, M4B or MOV file, a hidden picture track holding one picture for each chapter, at
  the same times as the chapter names.
- **`chap` reference:** the entry in an MP4 or MOV file that says which tracks hold the chapter names (and pictures).
- **ID3 tag, CHAP frame, APIC:** the tag at the start of an MP3 file; one CHAP frame per chapter; APIC is a picture,
  which can sit inside a CHAP frame.
- **BCP 47 tag:** a language tag such as `en`, `en-ZA` (English, South Africa), `zh-Hant-TW` (Chinese, Traditional
  script, Taiwan) or `sr-Latn` (Serbian in Latin letters). It is built from a language, then an optional script (four
  letters), region (two letters or three digits) and variants. RFC 5646 defines it.
- **ISO 639-2 code:** the older three-letter language code (`eng`, `fre`/`fra`). It has no region or script.
- **`mdhd` language and `elng`:** an MP4 track's three-letter language, and the optional extra box that holds a full
  BCP 47 tag.
- **IANA registry:** the official list of every valid language, script, region and variant subtag.
- **Loss item:** one line in the loss list shown before a save, under D-113.

---

## 1. Facts established (measured 3 December 2026, with sources)

All measurements used generated clips only, in the session scratch folder (`cp-mp4`, `cp-other`, `cp-web`). The tools
were:

- FFmpeg and FFprobe 9.0.2;
- MKVToolNix **103.0**, because 104.0 is not on this Mac (neither Homebrew, `/Applications`, nor the release build has
  it). Every MKVToolNix line below has to be repeated with 104.0; that repeat is part of package CP0;
- MP4Box (GPAC 26.07), exiftool, mediainfo;
- Apple's reader (AVFoundation), through throwaway Swift scripts of the same kind as `tools/chapterlocales.swift`.

No app was launched, no player was opened and no owner media was touched. Nothing here was watched in a player.

### 1.1 Chapter pictures in MP4, M4A, M4B and MOV

**What works with Apple's reader**, measured with AVFoundation `loadChapterMetadataGroups(...,
containingItemsWithCommonKeys: [.commonKeyArtwork])`:

- The layout is:
  - the main track (the video track in MP4 or MOV, the sound track in M4A or M4B) carries a `chap` reference;
  - that reference lists **both** the chapter text track and an image track;
  - the image track has handler `vide` and one picture sample for each chapter, at the same times as the chapter
    names.
- Each chapter group then holds a second item:
  - common key `artwork`;
  - data type `com.apple.metadata.datatype.JPEG` (or `.PNG`);
  - the picture's exact original bytes.
- **The order of the two IDs in the reference does not matter** (variants a and b).
- **A picture track that the `chap` reference does not name gives no pictures** (variant c).
- **The image track may be disabled or enabled.** Both work (variants a and d). An enabled one is reported as a
  second, visible video track, so the app should write a **disabled** one.
- **Sample entries:**
  - `jpeg` in MOV, and `mp4v` (JPEG inside, as FFmpeg writes it) in MP4, are read as JPEG;
  - `png ` in MOV gives PNG pictures;
  - `png ` in MP4 and M4A was **not measured**.
- **M4A and M4B** (same file, brand changed) work like MP4. How Apple Books treats it was not checked.
- **FFprobe** shows such an image track as a picture stream marked `attached_pic` and `timed_thumbnails`. It reads the
  chapter names as before.
- **Size** (JPEG, quality setting 3):
  - a busy 640×360 test picture is about 19.5 KB;
  - a busy 1280×720 test picture is about 56.5 KB;
  - a flat colour picture is about 0.7 KB;
  - a busy 640×360 PNG is about 26.7 KB;
  - the track itself adds well under 1 KB.

**What FFmpeg 9.0.2 does:**

- **Writing:** it cannot write working chapter pictures.
  - With `-disposition timed_thumbnails`, it puts the picture track in the file, but the `chap` reference names only
    the text track. Apple's reader then finds no pictures.
  - With `attached_pic`, only the first picture is kept ("Got more than one picture in stream N, ignoring").
  - Into `.m4a` (ipod muxer), it fails: "Could not find tag for codec mjpeg".
- **Copying a file that has pictures:**
  - `-map 0 -c copy` keeps the picture track as an ordinary video track, re-points `chap` to the text track only, and
    the pictures are lost to Apple's reader. It also adds a stray data track.
  - `-map 0:v:0 -map 0:a -map_chapters 0` drops the picture track.
  - So **any FFmpeg-based remux loses chapter pictures without a word**, unless our own writer puts them back.
- **Apple's documentation:** `chapterMetadataGroups(bestMatchingPreferredLanguages:)` says the groups include "items
  with the common key [artwork], if such items are present", and that the artwork item's locale need not match the
  title's locale. The "Chapter lists" page of the QuickTime File Format describes only the text track. Nothing public
  describes the picture track; the layout above is measured.

**Facts about this app:**

- `chapter_mp4.chapter_plan` refuses any file whose `chap` reference names a track that is not text: "This file keeps
  its chapters as pictures, which the editor cannot change." (#246.)
- `chapter_files.mp4_chapter_tracks` skips such tracks. So today chapter pictures are protected by refusal, never
  edited.

### 1.2 Chapter pictures in MP3 (ID3 CHAP with APIC)

- **The ID3 chapter addendum** (https://mutagen-specs.readthedocs.io/en/latest/id3/id3v2-chapters-1.0.html) allows
  sub-frames inside CHAP that "provide related material such as URLs and images". A CHAP frame holds an element ID,
  start and end in milliseconds, two byte offsets, then the sub-frames.
- **The APIC layout** (ID3v2.4 frames page) is: text encoding, MIME type, picture type, description, data. "image/png
  or image/jpeg should be used when interoperability is wanted."
- **Measured, version 2.3 tag** (plain frame sizes):
  - FFprobe reads three chapters with their names, and shows nothing of the pictures;
  - Apple's reader returns each chapter with its artwork (9 054, 247 and 247 bytes).
- **Measured, version 2.4 tag** (frame sizes in the "syncsafe" form the standard requires):
  - once any sub-frame inside a CHAP frame is 128 bytes or longer, **FFmpeg 9.0.2 reads no chapters at all**, and
    Apple's reader also failed in most variants;
  - the same happens with no picture, when a chapter **name** is long enough to make its sub-frame 128 bytes or more:
    a title of about 210 bytes gave 0 chapters in FFprobe and none in Apple's reader; a 60-byte title was read by both.
- **Consequences:**
  - (a) Chapter pictures in MP3 must be written in an **ID3v2.3** tag to be read by FFmpeg and Apple.
  - (b) **An existing fault (new tracker issue, section 9):** `chapter_sound.write_mp3` writes a new tag as version 4,
    and keeps version 4 tags as version 4. So an MP3 whose chapter names are long (about 118 UTF-8 bytes or more)
    gets chapters that FFmpeg and Apple cannot read.
    - The save's own check (which reads back through FFprobe) then refuses with "The chapters of the copy are not the
      chapters that were asked for", so nothing is lost. But such names can never be saved.
    - A version 2.4 file with chapter pictures that another program made shows **no chapters** in the editor, because
      `read_mp3` uses FFprobe. Saving is then refused by the frame-count check. That is safe, but useless.
- **FFmpeg copy of MP3 to MP3** with `-map_chapters 0`: keeps the CHAP times and names and **drops every APIC**. This
  is the cause of #261.
- **MP3 to M4A:** the names are kept and the pictures dropped.

### 1.3 Chapter pictures in MKV, WebM, FLAC and Ogg

- **Matroska has no chapter picture element.**
  - Sources: RFC 9559 (chapter elements: ChapterUID, times, flags, segment links, ChapterDisplay, ChapProcess); this
    repository's element table `src/matroska_details.py`.
  - The only binary chapter elements are ChapProcessPrivate and ChapProcessData, which hold DVD-style commands.
  - A picture could only be linked indirectly: a tag aimed at a chapter, or a file-naming convention. Neither is a
    standard, and no player is documented to use either.
- **Attachments:**
  - RFC 9559 section 21.1 names only **cover art** (`cover.jpg`, `small_cover.jpg`, `cover_land.jpg`).
  - **Measured:** FFmpeg shows **every** image attachment, whatever its name (`chapter-1.jpg` included), as a picture
    stream marked `attached_pic`, which is cover art.
  - `ffmpeg -map 0 -c copy` to MP4 turned all four test attachments into four MP4 cover-art (`covr`) items.
  - So storing chapter pictures as MKV attachments would make FFmpeg-based players and converters treat them as
    cover art.
- **WebM:**
  - The WebM container page lists Attachments as "Unsupported", and EditionEntry as unsupported.
  - mkvpropedit adds an attachment to a `.webm` anyway (measured), so the file is no longer a strict WebM file.
- **FLAC and Ogg:**
  - The Vorbis chapter convention (https://wiki.xiph.org/Chapter_Extension) has `CHAPTERxxx`, `CHAPTERxxxNAME` and an
    optional `CHAPTERxxxURL`, and no picture field.
  - A FLAC PICTURE block (RFC 9639 section 8.8) has a type, a MIME type, a description, a size and the data, and no
    time or chapter link.
  - Measured: FFprobe shows the chapters and the PICTURE block as unrelated things.
- **Players** (documentation only, nothing watched):
  - Jellyfin documents "chapter image extraction", meaning frames it extracts itself.
  - Plex has no official page; its forums describe "Generate chapter thumbnails" from the video.
  - Nothing was found documenting that VLC, IINA, mpv, Apple Books, the TV app or QuickTime Player show embedded MP4
    chapter pictures.
  - Apple Podcasts says that chapters "can include images" when supplied through the host, and gives a chapter-art
    template of 3000 × 3000 pixels, PNG or JPG, with no transparency
    (https://podcasters.apple.com/support/5528-chapter-art-template).

### 1.4 Language tags: what the specifications say

- **RFC 9559 section 12:**
  - Matroska versions 1 to 3 use the three-letter bibliographic ISO 639-2 code.
  - From version 4, "the forms defined in either [ISO639-2] or [RFC5646] MAY be used, although the form in [RFC5646]
    is RECOMMENDED".
  - "If both ... are used within the same Parent Element, then the Language element in the [ISO639-2] form MUST be
    ignored."
- **Chapter elements:**
  - `ChapLanguage` (0x437C, default `eng`);
  - `ChapLanguageBCP47` (0x437D, Matroska version 4), whose presence means "any ChapLanguage and ChapCountry elements
    ... MUST be ignored";
  - `ChapCountry` (0x437E, a two-letter region).
  - MKVToolNix's XML calls the BCP 47 element `ChapLanguageIETF`.
- **Tracks:** `Language` (default `eng`) and `LanguageBCP47` (0x22B59D), under the same rule.
- **Edition names** (matroska.org, not in RFC 9559): `EditionDisplay`, `EditionString` and `EditionLanguageIETF`.
- **The owner's belief is right, with two edges.**
  - A BCP 47 tag starts with a language subtag of **2 or 3 letters** (4 reserved; 5 to 8 allowed by the grammar, but
    none is registered).
  - So every ordinary tag is at least two characters.
  - The exceptions are a private-use tag (`x-…`) and the old "grandfathered" tags (`i-klingon`), which start with one
    letter.
  - Case does not matter in meaning. The convention is lower case, Title case for scripts (`Hant`) and upper case for
    regions (`ZA`) (RFC 5646 section 2.1.1).
- **ISO 639-2:**
  - `yue` (Cantonese) is **not** in ISO 639-2. It is ISO 639-3, an individual language within the Chinese
    macrolanguage `zho`/`chi`.
  - `hbs` (Serbo-Croatian) is **not** in ISO 639-2. It is an ISO 639-3 macrolanguage; its ISO 639-1 code `sh` is
    deprecated.
  - In the IANA registry, `yue` is a language with macrolanguage `zh` and also an extended-language subtag with prefix
    `zh`, while `hbs` is absent and `sh` is present.
  - Sources: Library of Congress code list; SIL ISO 639-3 pages; the IANA registry (File-Date 2026-11-30).
- **MP4 and QuickTime:**
  - `mdhd` holds a packed three-letter code. Apple's `AVAssetTrack.languageCode` is "an ISO 639-2/T language code".
  - The QuickTime `elng` box holds a BCP 47 tag that "overrides the media language if they are not consistent", with
    the advice to put "the most compatible language code" in `mdhd` ("eng" for "en-AU"), or `und` when there is none.
- **ID3:**
  - A chapter title (TIT2 inside CHAP) has **no language field** (measured from the frame layout).
  - Only COMM, USLT and TLAN carry ISO 639-2 codes.
- **Vorbis comments:** `CHAPTERxxxNAME` has no language.
- **IANA registry:**
  - It lives at https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry: one text file of
    about 733 KB, starting with `File-Date:`, with records separated by `%%`.
  - IANA and the IETF state that their protocol registries "may be freely used by any party for any purpose", under a
    CC0 1.0 dedication (https://www.iana.org/help/licensing-terms).
  - Whether this particular registry is on the list that statement covers was **not confirmed**; package LT1 checks
    it with one fetch. MKVToolNix and Unicode CLDR ship copies of it.
  - No update frequency is published. The file was dated 3 days before this plan.

### 1.5 Language tags: what MKVToolNix 103.0 does (measured)

- **Options:**
  - `mkvmerge --normalize-language-ietf` takes `canonical`, `extlang` or `off`, and defaults to canonical (help text,
    and NEWS for 67.0).
  - `mkvpropedit` has the same option, and states no default. It behaved as canonical in every test.
- **Case is always corrected,** even with `off`: `en-za` and `EN-za` become `en-ZA`.
- **Canonical form:**
  - `zh-yue` becomes `yue`;
  - `zh-cmn-Hans` becomes `cmn-Hans`;
  - `i-klingon` becomes `tlh`;
  - `hbs` becomes `sh`.
- **The legacy three-letter code is worked out by MKVToolNix itself. It ignores the value we write.** One row per tag:

  | Tag written | IETF code read back | Legacy code | Country added |
  |---|---|---|---|
  | `en-ZA` | `en-ZA` | `eng` | `za` |
  | `zh-Hant-TW` | `zh-Hant-TW` | `chi` | `tw` |
  | `sr-Latn-RS` | `sr-Latn-RS` | `srp` | `rs` |
  | `es-419` | `es-419` | `spa` | none (no country element for a number) |
  | `yue` | `yue` | `chi` (via the `zh` prefix, NEWS 67.0) | none |
  | `sh` / `hbs` | `sh` | `und` | none |
  | `x-private` | `x-private` | `und` | none |

  For `es-419`, the "Country added" cell assumes a three-digit region gives no ChapterCountry; this was not checked by
  reading the XML.
- **Refused:**
  - `english` ("Five- to eight-letter language codes are currently not supported");
  - `e` (bad structure);
  - `en-ZZZZZ` ("not part of the IANA registry").
  - One bad tag refuses the whole chapter file.
- **A legacy-only `ChapterLanguage` of `yue`, `hbs` or `xxx` is refused** ("is not a valid ISO 639-2 language code").
- **Tracks:** `--set language=en-ZA` gives `language=eng`, `language_ietf=en-ZA`; `yue` gives `chi`/`yue`; `hbs`
  gives `und`/`sh`.
- **WebM:** mkvpropedit writes no `ChapLanguageIETF` into WebM (#243, measured earlier).

### 1.6 Language tags: what this app does today, and where it loses region and script

- **The chapter model:**
  - It keeps one tag per name (`{'name', 'language'}`, `src/chapters.py`).
  - The tag must be listed exactly in `src/language-names.txt`, compared without regard to case.
  - That file holds 11 282 entries, including about 1 700 full regional and script tags such as `en-za`,
    `zh-hant-tw`, `sr-latn` and `es-419`.
  - Composed tags that are not listed are **refused**: `en-Latn-ZA`, `sr-Latn-RS` (unless listed), and any tag with a
    variant.
  - The keys are lower case, so a tag picked from the list is stored in lower case.
- **Matroska writing** (`chapters._write_names`): `ChapterLanguage` = `iso_639_2(tag)` and `ChapLanguageIETF` = the
  tag as stored.
- **MKV saves are refused today for every region or script tag, and for `yue`, `sh` and `hbs`.** Measured just now by
  calling `chapter_save.stage_matroska` from this branch on a generated MKV:

  | Tag | Result |
  |---|---|
  | `en` | saved |
  | `en-ZA`, `en-za`, `zh-Hant-TW`, `zh-hant-tw` | refused: "The chapters written into the copy are not the chapters that were asked for" |
  | `yue`, `sh`, `hbs` | refused by mkvpropedit: "'yue' is not a valid ISO 639-2 language code" (and the same for `hbs`) |

  - The region and script refusals come from MKVToolNix adding `ChapterCountry` (`za`), changing case, or changing the
    legacy code, while `chapter_save._canonical` compares every element exactly.
  - The `yue`, `sh` and `hbs` refusals happen because the app writes `yue` or `hbs` as the legacy code.
  - Nothing is lost, because the save is refused, but **the owner's "English (en-ZA)" chapter names cannot be saved
    into an MKV at all.** New bug issue in section 9. It also confirms #256 has a real effect.
- **MP4, M4A and MOV** (`chapter_mp4.packed_language`, `chapters.plain_languages`):
  - `mdhd` gets the ISO 639-2/T code of the language part only, and no `elng` is written (D-121 point 4).
  - A single `en-ZA` main language becomes `eng` **without a loss item**: `losses_for` counts the main tag as "held".
  - Two tags that reduce to one code (`en-GB` and `en-ZA`) lose the second, which *is* listed.
  - `yue` is written into `mdhd` as `yue`, and `hbs` as `hbs`, though neither is ISO 639-2/T. Apple reads them as
    `yue` and as `sr-Latn` (measured).
- **MP3, FLAC and Ogg:**
  - The chapter names carry no language. The main language counts as "held", so its tag is dropped **without a loss
    item**.
  - Other-language names are listed as lost (correct).
- **WebM:** the region and script go with `ChapLanguageIETF`. The worker warns (#243) but lists no item.
- **Track languages (not chapters)** already keep the region and script:
  - MP4 and MOV write `elng` (D-080, `put_back_regional_languages`);
  - MKV writes `language-ietf` through mkvpropedit.
  - The Metadata track editor checks a typed tag only by its shape and by ICU (`editor_language`), not against the
    IANA registry, and its picker (`TrackLanguagePicker`) lists ICU languages plus listed full tags.
- **The chapter editor's language field** (`LanguageField` in `src/ChapterEditor.swift`) is a text box with a menu of
  25 common languages, checked against the same list. It has no script or region picker.

### 1.7 Apple's reader and `elng` (measured; this changes the basis of D-121's "no elng" point)

| Chapter tracks in the file | Locales Apple lists | Names shown |
|---|---|---|
| one, `mdhd` eng + `elng` en-ZA | `en-ZA`, `en` | the same names under both |
| two, both `mdhd` eng, `elng` en-GB and en-ZA | `en-ZA`, `en`, `en-GB` | each track's own names; `en` shows the en-ZA names |
| the same two, **no** `elng` | `en` only | **the en-GB track is not offered at all** |
| `mdhd` zho + `elng` zh-Hant-TW | `zh-Hant-TW`, `zh` | |
| `mdhd` srp + `elng` sr-Latn | `sr-Latn`, `sr` | |
| `mdhd` und + `elng` en-ZA | `en-ZA`, `und` | |
| `mdhd` yue (no `elng`) | `yue` | |
| `mdhd` hbs (no `elng`) | `sr-Latn` | Serbo-Croatian is shown as Serbian |

- A sound track with `mdhd` eng and `elng` en-ZA reports `languageCode` eng and `extendedLanguageTag` en-ZA.
- **FFmpeg ignores `elng` everywhere** and reports the `mdhd` code.
- So `elng` costs one extra, duplicate entry in Apple's list of chapter languages (the bare language, here `en`). In
  return, it keeps the region and script, and it lets **two regional variants of one language** both reach Apple's
  reader, which is impossible without it.
- D-121 ruled `elng` out because of the duplicate entry. That fact still holds; what is new is what `elng` buys. This
  is owner question Q-B1.

---

## 2. Settled from recorded decisions and the owner's principles (not asked)

Each point names its source. These go into the new decision files listed in section 8.

1. **Pictures are kept, never dropped silently** (D-113, D-119 point 3). Every format or path that cannot hold a chapter
   picture lists one loss item per chapter picture left out, under a new kind `chapter-pictures` ("Chapter picture",
   cosmetic). The existing `chapter-parts` kind stays for MP3 links (WXXX and other sub-frames).
2. **Where pictures go:**
   - **MP4, M4A, M4B, M4V and MOV:** one disabled image track, named in the `chap` reference together with the text
     tracks. One JPEG sample per chapter of the first edition's top level, at the chapter times (as section 1.1
     measured).
   - **MP3:** an APIC sub-frame inside each chapter's CHAP frame, in an ID3v2.3 tag (sections 1.2 and 2.6).
   - **MKV and MKA:** not stored; listed. This depends on owner question Q-A1. The recommendation follows from "when
     unsure change nothing", because the only place (an image attachment) makes FFmpeg treat it as cover art.
   - **WebM, FLAC and Ogg:** not stored; listed (no place exists).
3. **One picture format: JPEG, baseline, sRGB, no transparency.** Source: "sensible and user-friendly": one format every
   reader in section 1 accepts.
   - Apple's reader also accepts PNG, but only in MOV was that measured.
   - A JPEG file within the limits is stored **byte for byte as given**, so it is never compressed twice.
   - Anything else (PNG, HEIC, TIFF, WebP, a JPEG over the limits, a grabbed frame) is converted once, at quality 90.
   - Transparency is flattened onto black.
4. **Size limits:**
   - the longest side is at most 1920 pixels for files with video and 3000 for sound-only files (Apple's chapter-art
     size);
   - at most 2 MB for each stored picture;
   - an input file over 50 MB, or over 16 000 pixels on a side, is refused with the reason.
   - A larger picture is scaled down, keeping its shape. It is never cropped, never stretched and never enlarged.
5. **Frame grabs are exact.**
   - "Use this frame" sends the **frame number**, as chapter times do (D-119 point 4). The worker decodes that frame at
     full size from the file, not from the player's 960-pixel preview.
   - It applies the picture's shape (non-square pixels made square) and its rotation (D-043).
   - It scales the frame to at most 1280 pixels on the longest side, because that is enough for a chapter list and
     measured about 57 KB.
   - HDR pictures (PQ or HLG) are tone-mapped to SDR when the bundled FFmpeg can do it (measured in CP0). Otherwise
     the grab is refused with the reason, never saved with wrong colours. Dolby Vision profile 5 is refused, because
     its colours cannot be decoded correctly without its own processing.
6. **MP3 tags that hold chapter pictures, or chapter names long enough to break version 2.4 readers, are written as
   ID3v2.3.**
   - Source: the measurement in 1.2 and D-113.
   - A file whose tag is already version 2.3 keeps it.
   - A version 2.4 tag is converted only when every frame converts exactly (for example the 2.4 date frame `TDRC`
     becomes `TYER`, `TDAT` and `TIME`).
   - Each frame that has no 2.3 form is a loss item, shown before the save. If the person does not agree, the save
     stops and nothing changes.
   - A version 2.4 tag whose chapters need nothing that breaks the readers stays version 2.4, as today.
7. **The automatic picture:** a setting, **off by default**.
   - Source: preferences become settings with the safe default, and "change nothing the person did not ask for".
   - Name: Settings → Chapters: "Give chapters without a picture the first frame of the chapter" (video files only).
   - When it is on, a save gives each picture-less chapter of a video file the frame at its start. These pictures are
     marked "automatic" in the editor, so the person can tell them from their own.
   - It is off by default because it adds data to files and needs a decode pass on every save.
8. **Pictures a file already has are read and kept.**
   - This lifts the refusal of #246 for image tracks that match the chapter list: same number of samples, JPEG or PNG.
   - A picture track of any other kind, or one with a different number of samples, is still refused with the reason,
     as now.
9. **Remuxes and audio exports carry the pictures across.**
   - An MP4-family or MP3 source's chapter pictures reach an MP4-family or MP3 output through our own writer, after the
     FFmpeg copy, the same way edited chapters already do (`chapter_save.apply_to_output`).
   - Where that cannot happen, each picture is a loss item. FFmpeg alone loses them (1.1, 1.2; #261).
10. **Language tags are full BCP 47 tags, checked against the IANA registry, in MKVToolNix's canonical form.**
    - Source: the owner's request, D-113, and the measurement in 1.5.
    - MKVToolNix rewrites every tag into canonical form anyway. Storing the same form is the only way the save check
      can compare exactly.
    - Every well-formed tag whose subtags are all registered is accepted, including `en-Latn-ZA`, `es-419`,
      `de-CH-1996`, `x-…` and a script- or region-only combination.
    - Unknown subtags, five-to-eight-letter languages (refused by MKVToolNix) and malformed tags are refused, with the
      reason.
11. **#256 (`yue`, `hbs`) is settled by the facts, not asked.**
    - The rule is: the three-letter legacy code of a tag is its ISO 639-2 code. If there is none, it is the ISO 639-2
      code of its macrolanguage (`yue` gives `chi`, `zho` in MP4). Otherwise it is `und` (`sh` gives `und`).
    - This is what MKVToolNix does, and it follows Apple's `elng` advice ("the most compatible language code").
    - The full tag is kept wherever the format has a place for it (MKV `ChapLanguageIETF`; MP4 `elng` if Q-B1 says
      yes).
    - `hbs` itself is not in the IANA registry, so the app stores `sh`, the registered tag, and shows the name
      "Serbo-Croatian".
12. **What a format cannot hold of a language tag is a loss item** (D-113). There is a new kind
    `chapter-language-detail` ("Language detail of chapter names", cosmetic). It is used:
    - when the region, script or variant is dropped: MP4 without `elng`, WebM, and two variants that collapse into
      one code;
    - when the language itself cannot be stored at all: MP3, FLAC and Ogg chapter names, except `und`.
13. **The language list stays one source of truth, in the worker** (the same reason as `src/loss_items.py`). The app
    asks the worker for the language lists and for each check. It never keeps its own rules.

---

## 3. Owner questions (only where principles clash)

**Q-A1. MKV files: where should chapter pictures go?**

- **Background:** MKV (Matroska) has no place for a picture belonging to one chapter (RFC 9559). The only way to keep a
  picture inside an MKV is as an attached file. We measured that FFmpeg, which IINA, mpv, VLC and many converters use,
  treats **every** attached picture as the file's **cover art**. So the chapter pictures would appear as extra cover
  pictures, and a later conversion to MP4 made four cover pictures out of them.
- **Options:**
  - **(a)** Do not store chapter pictures in MKV. The loss list says so before saving. The pictures are still used
    when the MKV is remuxed to MP4 or M4A from the editor, because they travel with the edited chapter list in the job.
  - **(b)** Store them as attached files named after each chapter (our own convention). The pictures survive in the
    MKV, but players and converters may show them as cover art. No player is known to show them as chapter pictures.
- **What each does for a person:**
  - With (a), their MKV is unchanged and its cover art stays right, but a picture chosen for an MKV chapter lasts
    only until the editor closes, unless they save an MP4-family file.
  - With (b), the pictures survive inside the MKV, and the cover art may look wrong in some players.
- **Recommendation: (a).** A tracker issue (section 9) waits for a real player convention.

**Q-B1. MP4, M4A and MOV: write the full language tag (`elng`) on chapter tracks?** D-121 says "The `elng` box was
measured too: Apple's reader then lists the track under two locales, so it is not written." That measurement still
holds. The new measurement (section 1.7) adds two facts:

- with `elng`, the region and script reach Apple's reader;
- two chapter tracks of one language with different regions (en-GB and en-ZA) both reach Apple's reader. Without
  `elng`, Apple offers only one of them, which is why the app drops the second today.

The cost: Apple's list of chapter languages shows one extra entry, the bare language (for example both "English (South
Africa)" and "English", with the same names). FFmpeg-based players ignore `elng`. Track languages already use `elng`
(D-080).

- **Options:**
  - **(a)** Write `elng` on a chapter track only when its tag says more than the three-letter code (a region,
    script, variant, or a language like `yue` with no code of its own). The `mdhd` field gets the most compatible
    code. A plain `en` gets no `elng`, so most files look exactly as today.
  - **(b)** Keep D-121: never write `elng`. The region and script are listed as lost before saving.
- **What each does for a person:**
  - With (a), an "English (South Africa)" chapter list is kept as such, and someone with both British and South
    African chapter names keeps both. In Apple's chapter-language menu, if a player shows one, "English" may appear
    beside "English (South Africa)".
  - With (b), the menu stays short, but the region is lost and the loss list says so.
- **Recommendation: (a)**, because it keeps what the person typed ("never lose a detail the format can hold", D-113),
  and it only shows the extra entry for files that use a region or script. If you choose (a), a new decision supersedes
  D-121 point 4 for this case only.

Nothing else needs the owner. Every other point is in section 2, applied from the principles and recorded decisions.

---

## 4. Design: chapter pictures

### 4.1 Data model (worker and app contract)

A chapter (`src/chapters.py` document) gains one optional field. Picture bytes never travel in the JSON:

```
chapter['picture'] = {
    'sha256': '…',               # the stored JPEG's digest; the key everywhere
    'width': 1280, 'height': 720, 'bytes': 56542,
    'origin': 'kept' | 'file' | 'frame' | 'automatic',
    'label': 'picture 1 234 at 0:01:02.500' | 'holiday.jpg' | 'from the file',
}
```

- **The picture store:**
  - a per-app-session folder `~/Library/Caches/MeedyaMuxer/ChapterPictures/<session id>/<sha256>.jpg`, created and
    removed by the app;
  - it is swept after a day if a crash leaves it, by the same rule as `job_control.sweep_staging`;
  - every job that needs pictures names the folder (`pictureFolder`);
  - the worker re-hashes each file before using it, and a mismatch stops the save with a plain message.
- **Where a picture comes from:**
  - a **kept** picture is read from the source file when the document is read, and stored in the folder;
  - an MP3 chapter's `id3Element` link (D-119 fixes) keeps working for links (WXXX);
  - the picture itself moves to `picture`, so a copied chapter carries its picture and a new chapter gets none.
- **Copying a chapter** (Duplicate, Copy to Another File) copies the `picture` field as it is. The bytes are already in
  the shared folder, so #254's kind of fault (a frame number meaning something else in another file) cannot happen.
- **Undo:** setting, replacing or removing a picture is an ordinary document change through the tab's `UndoManager`.

### 4.2 Worker commands (JSON in, JSON out, as the existing chapter commands)

- **`--chapter-picture`** takes `{'path', 'frame' | 'image', 'pictureFolder', 'hasVideo'}` and returns
  `{'picture': {...}}`.
  - With `frame`, it decodes that frame exactly (section 2, point 5).
  - With `image`, it reads the file (FFmpeg for JPEG, PNG, TIFF, WebP and BMP; macOS `sips` for HEIC, if CP0 shows
    FFmpeg cannot read it), applies the limits of section 2 points 3 and 4, writes `<sha256>.jpg`, and returns the
    fields.
  - Refusals are plain: "This image is 60 MB; the largest accepted is 50 MB." "This file is not a picture the app can
    read."
- **`--read-chapters`** (existing) also fills `picture` for kept pictures, storing them in `pictureFolder`.
- **`--check-chapters`** (existing) adds:
  - the picture checks (section 4.4);
  - one `chapter-pictures` loss item for each picture the output cannot hold;
  - one item for each automatic picture that will be **added** when the setting is on. This is not a loss; it tells
    the person what is added, so they see the file grow ("N chapter pictures will be added, about X MB").
- **`--save-chapters`** (existing) writes the pictures (section 4.5).
- **Remuxing → Chapters…:** the job carries `pictureFolder`. `apply_to_output` writes them.

### 4.3 The editor (app side)

- **The tree:**
  - a narrow **Picture** column with a 24-point-high thumbnail;
  - a dash for no picture;
  - a small "A" badge for automatic pictures;
  - a "not kept in MKV" badge on files whose output cannot hold pictures (the same style as the D-120 badges).
  - View → Show Chapter Pictures turns the column on or off. It is on by default for MP4-family and MP3 files.
- **The details pane, "Picture" section:**
  - a 160-point preview, the size in pixels and KB, and the origin label;
  - buttons:
    - **Choose Image…** (an open panel for JPEG, PNG, HEIC, TIFF and WebP);
    - **Use Shown Frame** (video files only);
    - **Remove Picture**;
    - **Use Automatic Picture**, shown only when the setting is on and the chapter has its own picture. It removes
      the person's picture, so the automatic one applies at save.
  - Dropping an image file on the preview or on a tree row sets that chapter's picture.
  - VoiceOver reads "Chapter picture, 1280 by 720, chosen from holiday.jpg" or "No chapter picture".
- **The player's action row:**
  - a new button, **Use This Frame as the Chapter Picture (P)**;
  - the key **P** works anywhere except in a text field, like I, O, N and G.
  - It grabs the shown frame and gives it to the chapter that contains the shown time:
    - the selected chapter if the time lies inside it (the deepest selected one);
    - otherwise, the top-level chapter of the selected edition whose start is at or before the time and whose end
      (or the next chapter's start) is after it.
  - The status line names the chapter: "Picture set for chapter 3, Opening Titles". It can be undone.
  - The button is disabled for sound-only files, with a help tag saying why.
  - While the grab runs, the button shows progress, and a second press is ignored.
- **The Edit menu** gets Choose Chapter Picture…, Use Shown Frame as Chapter Picture (P) and Remove Chapter Picture,
  so everything can be done by keyboard (plan section 6.8).
- **Settings → Chapters**, a new group:
  - the automatic-picture setting (section 2, point 7), which is also passed to the worker;
  - one line of help: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files. MKV, WebM, FLAC and Ogg cannot
    hold them."

### 4.4 Checks shown while editing (additions to plan section 6.5)

| Check | Level | Fix offered |
|---|---|---|
| A picture's stored file is missing or its digest differs | error | **Remove Picture** |
| MP4-family output: some chapters have pictures and some do not, and CP0 shows Apple's reader repeats or mixes up pictures across a picture-less chapter | error | **Use First Frame for the Others** (video), **Remove All Pictures** |
| A nested or later-edition chapter has a picture (MP4-family keeps only the first edition's top level, D-120) | warning; loss item | none |
| Output cannot hold pictures (MKV, WebM, FLAC, Ogg) | warning; loss items | none |
| Pictures would add more than 50 MB to the file | warning ("Chapter pictures add about 63 MB") | none |
| MP3 with a version 2.4 tag that must become 2.3 (section 2, point 6) | warning; loss items for frames that cannot convert | none |

### 4.5 Saving without a full remux

**The same safety rules as D-119 and D-121 apply, without change:**

- a staged copy beside the file (an APFS clone, or a full copy after a space check);
- the original is never opened for writing;
- the checks run on the copy;
- an atomic rename, with the original going to the Trash after agreement;
- the staged folder is removed on failure or Stop;
- a full copy that does not fit is refused, never done in place.

**MP4, M4A, M4B, M4V and MOV** (`src/chapter_mp4.py`):

1. `chapter_plan` recognises an image track named by `chap`, accepting `jpeg`, `mp4v` with JPEG inside, or `png `, with
   the same number of samples as the main text track.
2. The old image samples are overwritten with zeros, like the old names.
3. A new image track is built, in the same way as `chapter_track`:
   - handler `vide`, with `vmhd`;
   - sample entry `jpeg` for MOV, or `mp4v` with an `esds` naming JPEG (object type 0x6C) for the MP4 brands, as
     FFmpeg writes it; CP0 confirms M4A and M4B;
   - width and height of the largest picture;
   - `tkhd` flags "in movie", not enabled;
   - the same 90 000 clock and sample times as the text tracks (so the 13-hour limit of #247 applies equally);
   - one chunk, keeping the existing track ID when there was one.
4. The image track's ID goes **first** in the `chap` list, so the main-language text track stays **last** (D-121 point
   2). CP0 checks that FFmpeg still reads the main language.
5. The picture bytes go into the same small `mdat` at the end as the names, so no picture or sound byte of the film
   moves.
6. The index goes in place when it fits the reserve, as now. A new image track adds about 700 bytes plus 4 bytes for
   each chapter to the index.
7. If no chapter has a picture, there is no image track (an old one is removed).

**MP3** (`src/chapter_sound.py`):

1. Chapters are **read with our own ID3 parser** (already present), not FFprobe. So a version 2.4 file with large
   chapter frames shows its chapters, and the frame-count refusal no longer blocks it.
2. The CHAP frame gets an APIC sub-frame (encoding 0, MIME `image/jpeg`, picture type 0 "Other", empty description).
   CP0 checks whether type 0 or another type works better with Apple's reader.
3. The tag is written as version 2.3 under the rule in section 2, point 6.
4. Other sub-frames (links) follow the existing `id3Element` rules.

**MKV, WebM, FLAC and Ogg:** pictures are not written (Q-A1). The loss items are shown before the save, and the save
otherwise works as now.

**Checks after writing (additions):**

- *MP4 family:*
  - every picture sample's bytes equal the stored JPEG (digest);
  - the `chap` list names the image track;
  - the text tracks and every media packet are unchanged;
  - Apple's reader returns the artwork, in the tests (in the app only when #242's helper exists);
  - FFprobe still reads the main-language names.
- *MP3:*
  - our parser reads back each APIC's bytes;
  - FFprobe reads the same chapter count and names;
  - the sound bytes and the other frames are unchanged, except the frames converted under section 2, point 6, which
    are compared by value.

### 4.6 File size

| Content | Each picture | 20 chapters | 100 chapters |
|---|---|---|---|
| Grab, 1280 px, busy picture | about 57 KB | about 1.1 MB | about 5.7 MB |
| 640 px | about 20 KB | about 0.4 MB | about 2 MB |
| Sound-only file, 3000 px square art | up to 2 MB (limit); real photographs not yet measured (CP0) | up to 40 MB | up to 200 MB (the editor warns above 50 MB added; nothing is refused) |

- The table's "busy picture" figures were measured on a test pattern. Real photographs were not measured; CP0 measures
  five.
- In an MP3, the pictures sit in the tag at the start, so every change rewrites the whole file (already the case).
- In MP4-family files, they sit at the end, and an edit adds new bytes there. The old picture bytes are zeroed but
  remain until a full rewrite (a later "compact" action is filed as a deferral).

---

## 5. Design: language tags

### 5.1 One validator, in the worker

**A new module, `src/language_tags.py`:**

- It never runs a program, refuses bad input with a plain `ValueError` (D-092), and joins the fuzz set.
- It reads a bundled copy of the IANA registry, `src/language-subtag-registry.txt`, verbatim, with its `File-Date`.
- It provides:
  - `parse(tag)`: the RFC 5646 grammar, with one extlang only, as MKVToolNix enforces;
  - `check(tag)`: every subtag registered, and an extlang or variant prefix that fits. It returns the reason when not;
  - `canonical(tag)`: case convention; `Preferred-Value` replacements (`i-klingon` to `tlh`, `iw` to `he`, `zh-yue` to
    `yue`, `fr-FX` to `fr-FR`); extension ordering. This is the same result as MKVToolNix's canonical mode, and a test
    compares the two on 200 tags;
  - `legacy_code(tag, form)`: the ISO 639-2 code, bibliographic for Matroska or terminologic for MP4. It falls back to
    the macrolanguage, then to `und` (section 2, point 11);
  - `parts(tag)`: language, script, region and variants, each with an English name from the registry and a native
    name from `language-names.txt` where there is one;
  - `lists()`: the languages, scripts, regions and variants (with prefixes) for the app's picker.
- **`src/language-names.txt` stays** for display names. `chapters.valid_language` becomes `language_tags.check`. The
  old `THREE_LETTER_ONLY`, `TWO_TO_THREE` and the "listed exactly" rule are retired. The `yue` entry in
  `THREE_LETTER_ONLY` is the fault behind #256.

**Keeping the registry current:**

- `tools/update_language_registry.py` downloads the registry over HTTPS from IANA, checks its shape (first line
  `File-Date:`, records parse, no fewer subtags than before), and writes the file. The difference goes in the commit
  message (added and deprecated subtags).
- It is run by hand at each release step (run plan section 7). The release check prints the bundled `File-Date` and
  warns when it is over 180 days old. It never downloads during a build.
- Because the app's registry can be newer than MKVToolNix's, a tag that MKVToolNix rejects stops the save with
  MKVToolNix's own message (as now). Nothing is lost.

**Licence:** the IANA/IETF statement makes protocol registries free for any use (CC0 1.0). LT1 confirms with one fetch
that the language subtag registry is among them, and records the statement in `third_party/NOTICE` or the README's data
section. If it is not covered, the file is still a public registry that MKVToolNix and CLDR redistribute, and LT1
raises the point to the owner instead of guessing.

### 5.2 Mapping per output (writers)

| Output | Full tag kept? | What is written | Loss item when |
|---|---|---|---|
| MKV, MKA | yes | `ChapLanguageIETF` = canonical tag; `ChapterLanguage` = `legacy_code(…, bibliographic)`; `ChapterCountry` = the two-letter region in lower case, if any (what MKVToolNix 103.0 adds) | never |
| WebM | no | `ChapterLanguage` only (mkvpropedit drops the rest, #243) | the tag has a script, region or variant, or no ISO 639-2 code |
| MP4, M4A, M4B, MOV | per Q-B1 | `mdhd` = `legacy_code(…, terminologic)`; `elng` = canonical tag when it says more than that code (Q-B1 a) | Q-B1 b: the tag says more than the code; both: two tracks that cannot be told apart |
| MP3, FLAC, Ogg | no | nothing (no field exists) | any chapter-name language other than `und` |
| MKV edition names | yes | `EditionLanguageIETF` = canonical tag | never |

**The MKV save check** (`chapter_save._canonical`) changes in two ways:

- `ChapterLanguage` and `ChapterCountry` are **not compared** where `ChapLanguageIETF` is present, because RFC 9559
  says they "MUST be ignored" then, and MKVToolNix works them out itself;
- `ChapLanguageIETF` is compared after `canonical()` on both sides.

This removes the false refusals of section 1.6 without weakening the check of what matters.

Track languages (Metadata editor, remux write-back) use the same `check` and `canonical`. `editor_language`'s ICU path
is replaced, so a track and a chapter accept exactly the same tags.

### 5.3 The picker (app side)

A shared `LanguageTagPicker`. It replaces `LanguageField` in the chapter editor (names, Bulk "Set the language of all
names", Generate, Import) and `TrackLanguagePicker` in Metadata.

- **One search field** finds a language by English or native name or by code.
- **Then optional menus:**
  - **Script** (only the scripts the registry gives for that language first, then "Other scripts…");
  - **Region** (countries and areas such as 419 Latin America);
  - **Variant** (only those whose prefix fits).
- **A read-only line** shows the composed tag and its name: "en-ZA · English (South Africa)". A cross mark and the
  reason appear when it is not valid, for example "ZZ is not a registered region".
- **Custom Tag…** accepts a typed tag, checked by the worker.
- **Recently used tags** appear at the top. This is a per-viewer convenience, stored in `UserDefaults`.
- The lists come from the worker once per app run (`--language-tags`). Each typed tag is checked through
  `--check-language`, so the app holds no rules of its own. The answer is cached.
- A tag that the chosen output cannot keep fully shows a small note under the picker, for example "MP3 chapter names
  carry no language", taken from the same rule as the loss items.

### 5.4 Reading

- **MKV:** `ChapLanguageIETF` (canonical), else the legacy code mapped to its tag.
- **MP4:** `elng` if present (read from the track's `mdia`), else `mdhd`. This also fixes the reading of files that
  other programs wrote with `elng`, which today shows only the three-letter part.
- **MP3, FLAC, Ogg:** `und`, as now.

---

## 6. Tests (generated clips only, the real tools)

**Pictures (new files):**

- **`tests/test_chapter_pictures_model.py`:**
  - the picture field round trip;
  - digest checks;
  - Duplicate and Copy carry the picture;
  - Undo-level document changes;
  - each check in section 4.4;
  - the loss items for each output (MKV, WebM, FLAC, Ogg, nested and later-edition chapters).
- **`tests/test_chapter_pictures_grab.py`:**
  - frame N of an H.264 clip with B-frames, and of a variable-frame-rate clip, gives the exact picture: the test draws
    the frame number into the picture with `drawtext` where available, otherwise a colour per frame, and compares;
  - non-square pixels become square;
  - a rotated clip is turned;
  - an HDR10 clip is tone-mapped or refused (per CP0);
  - the size limits apply;
  - a JPEG within the limits is stored byte for byte;
  - PNG with transparency is flattened;
  - an image too large, or not an image, is refused.
- **`tests/test_chapter_pictures_mp4.py`:**
  - each of MP4, M4A, M4B and MOV, with an index in front (in-place case: the media region's digest is unchanged) and
    at the end;
  - add, replace and remove pictures;
  - a file with kept pictures is read, edited and written;
  - the old picture bytes are zeroed;
  - the `chap` order keeps the main language last (FFprobe names);
  - Apple's reader returns artwork with the exact bytes (skipped where Swift is unavailable);
  - a non-matching picture track is still refused;
  - Stop at each stage leaves the original's hash unchanged.
- **`tests/test_chapter_pictures_mp3.py`:**
  - a version 2.3 file: add and replace APIC; FFprobe and Apple read the chapters and the artwork;
  - a version 2.4 file: converted, with loss items for the frames that cannot convert; refused when not agreed;
  - the long-name fault of 1.2 is fixed: a 300-byte name saves and reads back in both readers. This test fails on the
    current code;
  - #261: an MP3 to MP3 remux keeps the pictures, or lists them.
- **`tests/test_chapter_pictures_outputs.py`:**
  - pictures carried MP4 to MP4, MP4 to M4A, MP3 to M4A and M4A to MP3 through a remux;
  - MKV, FLAC and Ogg outputs list one item per picture;
  - the automatic setting on and off.

**Languages (new files):**

- **`tests/test_language_tags.py`:**
  - the grammar;
  - every row of the table in 1.5 gives the same canonical tag and legacy code as MKVToolNix: run live against the
    installed mkvpropedit, and against fixed expected values when it is absent;
  - `hbs` gives `sh`; `yue` gives legacy `chi` / `zho`;
  - private-use and grandfathered tags;
  - refusals with reasons;
  - the fuzz harness;
  - the registry file parses and its `File-Date` is recorded.
- **`tests/test_chapters_save_mkv.py`** (additions): `en-ZA`, `en-za`, `zh-Hant-TW`, `sr-Latn-RS`, `es-419`,
  `de-CH-1996`, `yue` and `sh` all **save and read back**. These are the refusals measured in 1.6, so the test fails on
  the current code.
- **`tests/test_chapters_save_mp4.py`** (additions):
  - `mdhd` and `elng` per Q-B1;
  - en-GB plus en-ZA as two tracks;
  - Apple's locales as in 1.7;
  - reading `elng` back.
- **`tests/test_chapters_into_outputs.py`** (additions): the `chapter-language-detail` items for MP3, FLAC, Ogg and
  WebM, and for MP4 if Q-B1 b.
- **`tests/test_chapter_editor_contract.py`** (additions): the `--language-tags` and `--check-language` JSON, and the
  `picture` field, which the Swift side must decode.

**Swift:**

- a type-check;
- `tests/chapter_editor_check.swift` gains the picker's composition rules and the "which chapter gets the frame" rule.
  Both are pure functions, so they are tested without a window.

---

## 7. Work packages, in order

The general rules are those of run-plan section 1:

- one builder at a time;
- the full test suite and the decision check before each commit;
- documents in the same change;
- commit and push to `feature/audio-formats` marked "not yet reviewed".

**Tiers** (D-202 shape, owner rules of 16 and 18 November 2026):

- builders on Sonnet at medium effort, and Haiku at medium for documents;
- measurement gathered on Sonnet at medium effort, decided on Opus at high effort;
- every review on Opus at high effort.

**Where they fit:**

- These packages come after the HANDOFF "Next" items (1) and (2): the Opus re-check of the review fixes, and the
  owner's click-through #253.
- Exception: **LT0** fixes a fault in built but unreviewed code. It should join the current review-fix round.

| No. | Package | Tier | Files | Depends on | Opus review |
|---|---|---|---|---|---|
| LT0 | MKV saves of region, script, `yue` and `sh` tags: tags stored in canonical case; legacy code by the rule of section 2, point 11; the save check ignores `ChapterLanguage`/`ChapterCountry` when `ChapLanguageIETF` is present (#256 and the new bug) | Sonnet medium | `src/chapters.py`, `src/chapter_save.py`, `tests/test_chapters_save_mkv.py`, `tests/test_chapters_language_codes.py` | none | short, with the current re-check |
| LT1 | `src/language_tags.py`, the bundled IANA registry, `tools/update_language_registry.py`, licence note, fuzz entry; `chapters.valid_language` and `editor_language` moved onto it | Sonnet medium | those, `src/remux_helper.py`, `BuildApp.command` (bundle the file), `tests/test_language_tags.py`, `tests/test_fuzz_parsers.py` | LT0, the answer to Q-B1 not needed | with LT2 |
| LT2 | Per-format mapping and reading (section 5.2, 5.4); `chapter-language-detail` loss kind; `--language-tags`, `--check-language` | Sonnet medium | `src/chapters.py`, `src/chapter_mp4.py`, `src/chapter_files.py`, `src/loss_items.py`, `src/remux_helper.py`, tests | LT1, Q-B1 | **yes** |
| CP0 | Measurements: picture-less chapters among pictured ones (Apple); image ID first in `chap` with FFmpeg main language; `png ` and `mp4v` in M4A and M4B; APIC picture type; JPEG of 1 MB in ID3v2.3 in both readers; HEIC through FFmpeg 9.0.2 or `sips`; HDR tone-mapping in the bundled FFmpeg; five real-photo sizes (generated, for example from Apple's sample desktop pictures, never owner media); repeat 1.5 and the MKV attachment facts with MKVToolNix 104.0 when available | Sonnet medium to gather; Opus high to decide | this plan (facts appended as section 11) | none | the decision is Opus's |
| CP1 | Picture model, store, `--chapter-picture`, checks, `chapter-pictures` loss kind, the automatic setting in the worker | Sonnet medium | `src/chapters.py`, `src/chapter_files.py`, `src/loss_items.py`, `src/remux_helper.py`, new `src/chapter_pictures.py`, tests | CP0 | with CP2 |
| CP2 | MP4-family read and write of image tracks (lifts #246), its checks | Sonnet medium | `src/chapter_mp4.py`, `src/chapter_files.py`, `src/chapter_save.py`, `tests/test_chapter_pictures_mp4.py` | CP1 | **yes, on its own** (writes indexes) |
| CP3 | MP3: own reader for chapters, APIC in CHAP, ID3v2.3 writing and the 2.4 conversion with loss items; fixes the long-name fault and #261 | Sonnet medium | `src/chapter_sound.py`, `src/chapter_files.py`, `src/chapter_save.py`, `tests/test_chapter_pictures_mp3.py` | CP1 | **yes** (rewrites tags) |
| CP4 | Pictures through remuxes and audio exports; losses for MKV, WebM, FLAC and Ogg; automatic pictures at save | Sonnet medium | `src/remux_helper.py`, `src/chapter_save.py`, `tests/test_chapter_pictures_outputs.py` | CP2, CP3, Q-A1 | yes |
| LT3 | Swift `LanguageTagPicker` in the chapter editor and Metadata | Sonnet medium | `src/ChapterEditor.swift`, `src/MacRemuxHelperApp.swift`, `tests/chapter_editor_check.swift` | LT2 | with CP5 |
| CP5 | Swift picture column, details section, player button and P key, menus, drag and drop, Settings → Chapters | Sonnet medium | `src/ChapterEditor.swift`, `src/ChapterPlayer.swift`, `src/ChapterModel.swift`, `src/MacRemuxHelperApp.swift` | CP1 to CP4 contracts | **yes** |
| DOC | Guide (`## Chapter editor`: `### Chapter pictures`, `### Languages and regions`; Settings; shortcuts P), README data section and licence, PROJECT_PLAN section, decision files, issue comments | Haiku medium | docs | LT3, CP5 | no |
| R | Whole-feature review of LT and CP together | Opus high | read-only | all | is the review |

**Acceptance checks per package** (in addition to "all tests pass and the decision check passes"):

- **LT0:**
  - every tag in the table of 1.6 saves into MKV and reads back equal;
  - the tests fail on the old code;
  - no other chapter test changes its result.
- **LT1:**
  - the 200-tag comparison with mkvpropedit 103.0 agrees, or each difference is listed and explained;
  - a malformed tag gives a plain reason;
  - the registry's `File-Date` is printed by the release check;
  - the licence fact is recorded with its URL.
- **LT2:**
  - every row of 5.2 is tested on a real file of that format;
  - Apple's locales match section 1.7 for the chosen Q-B1 option;
  - no language detail disappears without a loss item: a test walks every output and every tag kind.
- **CP0:**
  - each item measured, or "not measurable here" with the reason;
  - the checks of 4.4 confirmed or corrected;
  - the decision file for picture-less chapters written.
- **CP2 and CP3:**
  - every test in section 6 for their format;
  - the original's hash is unchanged until the final rename, checked by stopping at each stage;
  - Apple's reader returns the exact bytes.
- **CP5 and LT3:**
  - the Swift type-check and a normal `./BuildApp.command` build;
  - the contract tests pass;
  - no app launch by a model; the human list goes to the owner.

**Human click-through list (for the owner, to add to #253 or a new checklist issue):**

1. In the editor, on an MP4 film: select chapter 3, play to a good frame, press **P**. The thumbnail appears on chapter
   3; Undo removes it.
2. **Choose Image…** with a JPEG, a PNG with transparency and an iPhone HEIC photo. Each appears; the details show the
   size; **Remove Picture** works; drag a picture onto another row.
3. Save. Open the file in QuickTime Player and the TV app: are the chapter pictures shown in the chapter menu?
4. The same for an M4A and an M4B in the Music app and Apple Books.
5. An MP3 with chapter pictures in the Music app, and in a podcast app that reads MP3 chapters if you use one.
6. VLC, IINA and Plex on the MP4: expected to show no embedded pictures, or their own thumbnails. Note what each does.
7. Language picker: choose English, then region South Africa. The line reads "en-ZA · English (South Africa)". Save an
   MKV and confirm MKVToolNix GUI's chapter editor shows "English (en-ZA)".
8. MP4 with en-GB and en-ZA chapter names (if Q-B1 a): does QuickTime Player show a chapter-language choice, and what
   does it list?
9. VoiceOver on the picture section and the picker.

---

## 8. Decisions recorded (numbers corrected 3 December 2026)

The plan first used D-122 to D-126; D-122 was taken meanwhile (edits follow fast start), so the register's next free
numbers were used, one file for each decision (`docs/decisions/README.md` is the index):

- **D-123. Language tags** (LT0 to LT2): full BCP 47 tags checked against the bundled IANA registry in MKVToolNix's
  canonical form, the legacy-code rule (settles #256), the MKV save check, the registry update tool.
- **D-124. `elng` on MP4, M4A and MOV chapter tracks** (owner answer Q-B1 = a): only when a tag says more than its
  three-letter code; replaces D-121 point 4 for that case (D-121 carries the "Superseded in part by" note).
- **D-125. Chapter pictures: where they are stored** (owner answer Q-A1 = a: not in MKV), the image-track layout, the
  loss kind `chapter-pictures`, pictures carried through remuxes.
- **D-126. Chapter picture rules**: JPEG only, limits, exact frame grabs, HDR, the automatic first-frame picture as a
  setting (off), and chapters without a picture in MP4-family files (from CP0).
- **D-127. MP3 chapter tags with pictures or long chapter names are written as ID3v2.3.**
- **Register upkeep:** each record has its README row, and `MINIMUM_ROWS` is raised. D-121's file only gained its
  "Superseded in part by" note, as the owner allowed.

---

## 9. Tracker issue texts (for the lead to file; labels `enhancement` or `bug` plus a status label)

Each body ends with "Plan: docs/plans/chapter-pictures-and-language-tags.md".

**1. (bug) Chapter editor: MKV chapter names with a region or script (en-ZA, zh-Hant-TW), or in yue or sh, cannot be
saved.**

Measured on this branch: `stage_matroska` refuses them. MKVToolNix 103.0 adds `ChapterCountry` (za), corrects the case,
and works out its own legacy code (`chi` for yue, `und` for sh), while our check compares every element exactly. It
also rejects our legacy codes `yue` and `hbs` outright. Nothing is lost (the save is refused), but such names can never
be saved. Fix: package LT0. Related: #256.

**2. (bug) MP3 chapters: FFmpeg 9.0.2 reads no chapters, and Apple's reader usually none, from an ID3v2.4 tag once a
chapter sub-frame is 128 bytes or more.**

Measured with generated files. A chapter name of about 118 UTF-8 bytes or more, or any chapter picture, triggers it.
The app writes new tags as version 2.4, so long names cannot be saved (the save is refused by its own check), and a
version 2.4 file with chapter pictures shows no chapters in the editor. Fix: package CP3 (D-124).

**3. (feature) Chapter pictures: the person's own picture or a frame from the player, kept in MP4, M4A, M4B, MOV and
MP3, listed as lost elsewhere.**

Covers request A. Packages CP0 to CP5. Replaces the scope of #246 and fixes #261.

**4. (feature) Language tags with script, region and variant, checked against the IANA registry, with a picker.**

Covers request B: full BCP 47 tags in chapters and tracks, per-format mapping, and loss items where a format cannot
keep them. Packages LT1 to LT3. Settles #256.

**5. (bug) A region or script of a chapter-name language disappears without a loss item in MP4, MP3, FLAC and Ogg.**

`chapters.losses_for` counts the main language as held even when only its three-letter code (MP4) or nothing (MP3,
FLAC, Ogg) is written. Fix: package LT2 (`chapter-language-detail`).

**6. (bug, to confirm in CP4) An MP4 or MOV remux loses chapter pictures without a loss item.**

Measured: FFmpeg keeps the picture track as an ordinary track but drops it from `chap` (`-map 0`), or drops it
entirely. Confirm which path the app's remux takes, then fix in CP4.

**7. (deferral) MKV chapter pictures by an attachment convention**, if Q-A1 is (a).

Revisit when a player documents one. The cover-art side effect is measured.

**8. (deferral) Compact an MP4 after several picture edits.**

Zeroed old picture bytes stay until a full rewrite. Offer a "Rewrite file to reclaim space" action with the space and
time shown (it relates to deferral #232's full-rewrite action).

**9. (deferral) Chapter pictures in joins.**

Joins build their chapter list automatically (D-010) and refuse MP4 clips with chapters (#43). Pictures in joined
files are out of scope until #233.

**Comments on existing issues:**

- #246: superseded by issue 3, which keeps the refusal only for picture tracks that do not match.
- #256: settled by D-125 (legacy code via the macrolanguage or `und`; the full tag kept). The fix is LT0 plus LT1.
- #261: the cause is measured: FFmpeg drops APIC inside CHAP. It is fixed in CP3 and CP4.
- #243: WebM language detail becomes a listed loss item in LT2.
- #247: the 13-hour limit applies to the image track too; there is no new limit.
- #242: Apple's reader check would also cover pictures when the helper exists.
- #227, #229: the new loss kinds `chapter-pictures` and `chapter-language-detail`.
- #253: the human list in section 7 is added.

---

## 10. Lines for HANDOFF, run plan and PROJECT_PLAN (when the lead files the issues)

**`docs/HANDOFF.md`** (overwritten; these are its new lines):

- Under **Next**, after (2): "(2a) LT0, MKV chapter languages with a region or script, and yue and sh, cannot be saved
  (bug issue 1 of `docs/plans/chapter-pictures-and-language-tags.md`), with the current review-fix round. Then, after
  the existing queue: LT1, LT2, CP0 to CP4, LT3 and CP5, DOC, then the Opus review R."
- Under **Waits on the owner**, add: "Q-A1 (chapter pictures in MKV: not stored, or as attachments that players may
  show as cover art; recommended: not stored) and Q-B1 (write `elng` on MP4 chapter tracks for regions and scripts,
  which partly supersedes D-121; recommended: yes)."

**`docs/plans/run-plan.md`:**

- At the end, under "Added after the plan was written", add: "**Chapter pictures and language tags (3 December
  2026).** Plan, facts, packages and acceptance checks in `docs/plans/chapter-pictures-and-language-tags.md`. LT0 joins
  the current review-fix round; the rest follows the existing queue in the order of its section 7. Owner questions
  Q-A1 and Q-B1."
- Section 7 (release build), step 4 checks: add "the bundled language registry's File-Date is printed (warn over 180
  days)".

**`docs/PROJECT_PLAN.md`:** a new last section, "Chapter pictures and language tags", written by DOC when the packages
land (what is built, tested, not tested, and what waits on the owner).

**`docs/plans/resume-guide.md`,** "How to start", item 3: add "and
`docs/plans/chapter-pictures-and-language-tags.md` for chapter pictures and language tags".

---

## 11. Facts added by package CP0 (measured 3 December 2026, generated clips only)

Tools: FFmpeg and FFprobe 9.0.2; the **official MKVToolNix 104.0** (DMG `MKVToolNix-104.0-1-arm64.dmg`, SHA-256
`ce350923...3bd5`, read-only mount; the three programs and Qt Core match `third_party/mkvtoolnix/SHA256SUMS`, signer
team H4MM26UAYB; copied to a scratch folder and the image detached; `/Applications/MKVToolNix.app`, which is 103.0, was
not touched); Apple's reader through scratch Swift programs; a scratch picture-track writer (now
`chapter_mp4.image_track`). Nothing was played, no app was launched.

- **MKVToolNix 104.0 behaves as 103.0** for everything in 1.5: the table of canonical tags and legacy codes, the
  refusals (`english`, `e`, `en-ZZZZZ`, legacy-only `yue`, `hbs`, `xxx`), `es-419` with no country, `hbs` stored as `sh`.
  203 tags compared: 10 differences, all explained in D-123. New: **WebM** gets `ChapterCountry` (`za` for `en-ZA`),
  though it drops `ChapLanguageIETF`; so WebM keeps the three-letter code and a two-letter country, and loses script
  and variant (narrows the WebM line of D-124).
- **MKV attachments (104.0):** four image attachments named `chapter-N.jpg` show in FFprobe as four `attached_pic`
  streams; `ffmpeg -map 0 -c copy` to MP4 gives four cover pictures in one `covr` box. `mkvpropedit` adds an attachment
  to a `.webm`, and `mkvmerge` then reports the container as Matroska. Same as 103.0, so Q-A1 (a) stands.
- **Image track layout confirmed** for MP4, M4A (and `.m4b` by extension) and MOV with the writer of
  `chapter_mp4.image_track` (`mp4v` + `esds` 0x6C in MP4 and M4A, `jpeg` in MOV, `vide` handler, not enabled): Apple's
  reader returns each chapter's artwork as JPEG with the exact byte count. FFprobe still reads the main-language names
  whether the image id comes **first or last** in `chap`, so it goes first (the main text track stays last, D-121).
  Not measured: the M4B file brand (only the extension), `png ` entries (moot: pictures are JPEG only, D-126).
- **Chapters without a picture, in an MP4-family file:** Apple's reader **repeats the previous picture** for a chapter
  with none (chapter B shows chapter A's picture), shows the first picture on a chapter before it, and with one picture
  only shows it on every chapter. So a mix is wrong in Apple's players: the check of 4.4 is an **error** with the
  fixes "Use First Frame for the Others" (video) and "Remove All Pictures" (D-126).
- **ID3v2.3 with chapter pictures** (generated MP3): FFprobe reads the chapters, Apple's reader returns every picture
  with its exact bytes, for picture type 0 (Other) and 3 (Cover), for pictures of 1.6 KB and of **1.5 MB**. Version 2.4
  with a picture: **neither reader finds any chapter** (confirmed); version 2.4 without pictures and short names works.
  Type 0 is written (a type 3 picture could be taken for the file's cover).
- **HEIC:** FFmpeg 9.0.2 decodes a HEIC grid whole (6016 x 6016 test file from the system's desktop pictures), but it
  does no colour conversion (an iPhone's Display P3 would be taken as sRGB). `sips` reads HEIC and converts to sRGB, in
  about 0.3 seconds. So `sips` is the reader of picture files, FFmpeg the fallback and the frame grabber.
- **HDR:** this FFmpeg has no `zscale` and no `libplacebo`; only the plain `tonemap` filter, which expects linear
  light, so PQ and HLG frames cannot be tone-mapped correctly. HDR grabs are refused with the reason; the worker looks
  for `zscale` at run time, so a build that has it can map them (not tested here).
- **Real picture sizes** (JPEG quality 90 through `sips`, three of the system's desktop pictures): 640 px: 52 to 146 KB;
  1280 px: 153 to 422 KB; 1920 px: 314 to 808 KB; 3000 px: 0.8 to 1.8 MB. So the table of 4.6 is low for photographs:
  100 chapters at 1280 px are about 15 to 42 MB. The warning at 50 MB added stands; a 3000 px picture can reach the
  2 MB limit and is then saved at lower quality.
- **Correction to section 1.7 (found while building, D-125):** the table says Apple's `en` entry "shows the en-ZA names"
  and that a plain track would be hidden. That came from a measuring program that printed the first item of each
  chapter group. A group for a bare language holds the title of every track of that language, each with its own
  locale; picking the item with the locale asked for gives each track's own names (`en` beside `en-US`, and `en-GB`
  beside `en-ZA`). Nothing is hidden. The extra bare-language entry remains.
- **Found while building:** the remux of a file with chapter pictures stopped with "Track 3 changed its disposition"
  (issue 6, #271): FFmpeg lists the picture track as a cover picture. Fixed in CP4 (D-126). In a version 2.4 MP3 tag,
  FFmpeg fails when a sub-frame body is 128 bytes or more (a title of about 126 bytes); Apple's reader still read
  long titles without a picture, so the plan's "Apple also failed" holds only with a picture (D-128). WebM gets
  `ChapterCountry` from mkvpropedit (two-letter region kept, script lost).
