# The `.meedyameta` file, schema version 1.0

**Status:** draft, normative for MeedyaMuxer until it moves to MeedyaSuite-specs (see [README.md](README.md)).
Written 7 December 2026. Decisions: D-248 to D-263 in [../decisions/README.md](../decisions/README.md). Tracker:
[#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406) (umbrella), #407 (this specification).
Amended 13 December 2026 for the chapter-analysis block (D-348, D-388, D-389: sections 13.2, 13.5, 18.3, 20 and 23).
Schema: [meedyameta.schema.json](meedyameta.schema.json). Shared test vectors:
[../../tests/vectors/meedyameta/](../../tests/vectors/meedyameta/index.json).

## 1. What the file is for

A `.meedyameta` file sits beside a media file and holds a **complete copy of everything known about it that is not
the sound and picture themselves**: every tag, every chapter set (edition) and chapter, every picture (front and back
covers, still and animated cover art in square and portrait shapes, chapter pictures, logos, background art,
thumbnail sheets), booklets (PDF) and other items such as fonts and lyrics. It holds all of it, including what the media
file also holds, so that it is a self-sufficient copy (D-249). Every MeedyaSuite app reads and writes the same format.

It exists because many formats cannot hold everything (MKV has no chapter pictures, MP4 holds one chapter list), and
because a complete copy beside the file survives a format change.

The file is **untrusted input** to every reader, even one the same app wrote, because anyone can put a file beside a
video (D-257).

## 2. Words used

- **Media file**: the video or sound file being described, such as `Concert.mkv`.
- **Sidecar** or **manifest**: the `.meedyameta` file.
- **Entry**: the part of a manifest that describes one media file. One manifest may hold several entries (section 6).
- **Asset**: one binary item (a picture, a video clip, a PDF, a font), stored once in the manifest and referred to by
  its SHA-256 digest.
- **Reader** and **writer**: any program that reads or writes the file. Most apps are both.
- **Must**, **must not**, **should**, **may**: "must" is a rule; a file or program that breaks it does not conform.
  "Should" is the expected behaviour unless there is a stated reason. "May" is allowed.
- **Refuse the file**: use nothing from the manifest, show the reason in plain words ending "Nothing was changed.",
  and open the media file normally. **Refuse the item**: use the rest of the manifest, mark that one item unavailable
  with its reason.
- **Read-only**: show what can be shown; never write, replace, move or delete the file.
- Sizes: KiB = 1,024 bytes, MiB = 1,048,576 bytes, GiB = 1,073,741,824 bytes. Every limit is also given in bytes.

## 3. Encoding and numbers

1. The file is JSON ([RFC 8259](https://www.rfc-editor.org/rfc/rfc8259.html)) encoded as UTF-8
   ([RFC 3629](https://www.rfc-editor.org/rfc/rfc3629.html)). One object at the top. **No byte-order mark** (reason
   `bom`).
2. Invalid UTF-8, and a `\uD800`-style escape for half a surrogate pair, refuse the file (`bad-utf8`). Unescaped
   control characters inside strings refuse it (`bad-json`), as RFC 8259 requires.
3. A member name may appear **once** in an object (`duplicate-key`).
4. **Every number is an integer** between -(2^53 - 1) and 2^53 - 1 (9,007,199,254,740,991), written with at most 16
   digits. A number with a decimal point or an exponent is refused even when its value is whole (`fraction-number`);
   `NaN` and `Infinity` are refused (`non-finite-number`); a larger integer is refused (`integer-too-large`) by
   counting its digits **before** converting it. This holds for every version with major number 1: a later minor
   version that needs a fraction writes it as a string or as `{"num": n, "den": d}`.
5. Objects and arrays nest at most **64** deep (`too-deep`), counted by a linear scan before any recursive parser
   sees the text.
6. Text is kept exactly as written. Readers do not normalise tag values or names. File names are compared after
   Unicode normalisation form C ([UAX #15](https://unicode.org/reports/tr15/)), because macOS may store a name
   decomposed.
7. Times of day (`written`) are UTC in the form `2026-12-07T15:00:00Z`.

## 4. Name and place (D-248)

1. The manifest is named after the media file name **without its ending**, plus `.meedyameta`: `Concert.mkv`,
   `Concert.mp4` and `Concert.flac` all use `Concert.meedyameta`. The ending is the part from the last dot, when that
   dot is not the first character of the name (`Concert.2024.mkv` uses `Concert.2024.meedyameta`; a name with no
   ending uses the whole name).
2. It sits in the **same folder** as the media file. It never refers to a file in another folder.
3. Because several media files may share one manifest, it holds **one entry per media file** (section 6), and a
   writer only ever changes the entry of the media file it saved.
4. When a media file takes a numbered name (`Concert (2).mkv`, specs D-034), its entry goes into the manifest of that
   name (`Concert (2).meedyameta`).
5. Proposed media type `application/vnd.meedyasuite.meedyameta+json` (not registered with IANA); Apple type
   identifier `com.meedyasuite.meedyameta`, conforming to `public.json`, so Finder shows it as a document, not media.

## 5. The top level

### 5.1 Members

| Member | Required | What it holds |
|---|---|---|
| `format` | yes | exactly `"meedyameta"` (otherwise `not-meedyameta`) |
| `schemaVersion` | yes | `"MAJOR.MINOR"` as a string; this document is `"1.0"` |
| `mustUnderstand` | no | names a reader must know before it may use the file (5.3); empty or absent in 1.0 |
| `generator` | yes | the app that last wrote the file: `{"app", "version", "build"}`; never a path, user, computer or account |
| `written` | yes | when the file was last written (UTC) |
| `entries` | yes | 1 to 64 entries, one per media file (section 6) |
| `assets` | no | the shared pool of binary items, keyed by digest (section 11); written **last** (17.6) |
| `extensions` | no | per-app data at file level (13.2) |
| `integrity` | no | `{"documentDigest"}` (14.5) |

Any other member is unknown and is kept (section 13).

### 5.2 Versions (D-253)

- A **minor** change only adds things. A reader that knows 1.0 reads a 1.3 file, uses what it knows and keeps the
  rest. A writer **never lowers** `schemaVersion`: it writes the higher of the file's version and its own.
- A **major** change alters meaning. A reader that does not know the major version treats the file as read-only
  (`newer-major`); it may show `generator` and each entry's `media.fileName` to say which app wrote it, and must not
  use anything else.

### 5.3 `mustUnderstand`

A list of section or extension names whose meaning changes other sections (the idea of `crit` in
[RFC 7515](https://www.rfc-editor.org/rfc/rfc7515.html)). If it names anything the reader does not know, the file
is read-only (`must-understand`). Version 1.0 defines no names.

## 6. Entries: which media file each part describes

### 6.1 Entry members

| Member | Required | What it holds |
|---|---|---|
| `entryId` | yes | 32 lower-case hex digits, random (128 bits), made when the entry is created and kept when it is updated |
| `media` | yes | the identity of the media file (6.2) |
| `generator`, `written` | yes | the app that last wrote this entry, and when |
| `tags` | no | tag records (section 7) |
| `editions` | no | chapter sets and chapters (section 8) |
| `pictures` | no | pictures and their roles (section 9) |
| `attachments` | no | booklets, fonts, lyrics and other items (section 10) |
| `losses` | no | what the media file itself does not hold, so this entry holds the only copy (section 12) |
| `omitted` | no | items the writer could not keep, with the reason (section 12) |
| `extensions` | no | per-app data for this entry (13.2) |

### 6.2 Identity (`media`) (D-254)

| Member | Required | Meaning |
|---|---|---|
| `fileName` | yes | the media file's name with its ending, no folder; 1 to 255 characters; no `/`, `\`, NUL or other control character, not `.` or `..`, not starting with `~` or a drive letter such as `C:` (`path-in-name`) |
| `container` | yes | `matroska` (MKV, MKA, MK3D), `webm`, `mp4` (MP4, M4V, M4A, M4B), `mov`, `mp3`, `flac`, `ogg`, `wav`, `aiff`, `mpegts`, or another short lower-case name |
| `sizeBytes` | yes | exact size in bytes |
| `durationNs` | yes | duration in whole nanoseconds, or `null` when no probe can state one |
| `fingerprint` | yes | `{"algorithm": "sha256-ht4m", "value": "<64 hex>"}` (14.2) |
| `sha256` | no | SHA-256 of the whole file, written only when the writer has just read every byte anyway |
| `segmentUid` | no | Matroska SegmentUID, 32 lower-case hex digits |
| `contentDigest` | no | `{"algorithm", "value"}`: a digest of the packets, compared only between equal algorithm names (14.4) |
| `streams` | no | `[{"index", "type", "codec", "trackUid", "packetCount"}]`, descriptive only |

The file's modification date is **never** used: copying and cloud sync change it.

### 6.3 Choosing the entry for a media file

For a media file M, a reader opens the manifest named by section 4 and sorts every entry into one of these:

1. **Same file.** `container` equal, `sizeBytes` equal, `fingerprint` equal (same algorithm and value), and the
   durations agree (both `null`, or within 1,000,000 ns, because different probes round differently). When
   `sha256` is present on both sides it must also be equal. The name is not required to match: a copied or renamed
   file is still the same file, and the reader shows the name difference (`name-differs`); a writer updates
   `fileName`.
2. **Same content in another wrapper.** Not the same file, but both sides have a `contentDigest` with the same
   algorithm and the values are equal. The reader **offers** to use the entry; it applies it without asking only
   when the app itself made M from that source in the same job.
3. **Stale.** Same `fileName` and `container` as M (after NFC), but not rule 1 or 2: it describes another version of
   this file. Shown in Properties as "describes a different version of this file"; nothing from it is applied, nothing
   is deleted. The person may Attach it (after a preview of what it holds) or remove it.
4. **Another media file.** Anything else. It belongs to another file of the same base name (or to one that is no
   longer there). It is never changed, applied or removed by a reader or a writer acting for M.

If **exactly one** entry is "same file", it is used. If **two or more** are, the reader uses none and shows
`entries-conflict`; a writer does not write that manifest automatically and asks the person which entry to keep. If
none is, but a "same content" entry exists, rule 2 applies; otherwise M has no entry.

### 6.4 Sharing one manifest safely (D-248)

- Each entry is a **full and independent copy** for its own media file (D-249). `Concert.mkv` and `Concert.mp4` each
  have their own entry; neither depends on the other.
- A writer acting for M replaces **only** the entry that is "same file" for M as it was **before** the writer changed
  M (the writer worked that identity out when it read M), or the entry that is "same file" for M now. If there is
  none, it **adds** a new entry. It never edits, reorders or removes any other entry, and writes every other entry
  back exactly as it read it.
- Assets are shared: identical bytes are stored once (section 11), and an asset is removed only when nothing in the
  whole file refers to it (13.4).
- More than 64 entries refuse the file (`too-many`); a writer that would need a 65th entry does not write and says so.

### 6.5 Entries that disagree

When the manifest holds entries for other media files that are present in the folder, the reader compares the used
entry with each of them on: file-level tags with the same `name` (compared by name only, ignoring letter case; `standard` is not compared, because
the same title is `matroska` in an MKV entry and `mp4-ilst` in an MP4 entry), the default edition's chapter start
times and first names, and the `cover-front` assets. If any differ, it shows a **visible note** (`entries-differ`),
for example "Concert.meedyameta also describes Concert.mp4, and its details differ: TITLE, chapters." The note is
information only. No reader or writer "fixes" another entry; the person may copy details across in an editor.

## 7. Tags

A list of tag records, so that several values, languages, scopes and the origin of each value survive:

```json
{"scope": {"kind": "file"}, "name": "TITLE", "standard": "matroska",
 "values": [{"text": "Live in Chicago", "language": "en"}], "source": {"kind": "catalog", "provider": "musicbrainz"},
 "inMedia": true}
```

- `scope.kind`: `file`; `track` with `streamIndex` and, for Matroska, `trackUid`; `edition` with `editionUid`;
  `chapter` with `chapter` (a chapter reference, 8.3); `attachment` with `asset`. Unknown kinds are kept.
- `name`: 1 to 256 characters. Standard names where a standard exists (Matroska tag names, Picard names for
  MusicBrainz IDs, ID3 frame IDs, MP4 atom names); the suite's own names as `MeedyaMeta:<Name>`, spelled out, from the
  shared MeedyaSuite tag registry.
- `standard`: where the name comes from (`matroska`, `id3v2`, `mp4-ilst`, `vorbis`, `ape`, `picard`, `meedyameta`).
- `values`: 1 to 1,024 values, each either `{"text", "language"}` (text up to 65,536 characters; `language` a BCP 47
  tag, [RFC 5646](https://www.rfc-editor.org/rfc/rfc5646.html)) or `{"asset"}` for a binary value (such as a Matroska
  binary tag). Never both.
- `source.kind`: `file` (read from the media), `catalog` (with `provider`), `person` (typed by the user), `app` (worked
  out). A URL with a key or token in it is never stored anywhere.
- `inMedia`: `true` when the media file holds this record too, `false` when this entry holds the only copy; absent
  when unknown.

## 8. Editions and chapters (D-262)

The chapter model of MeedyaMuxer's `src/engine/chapters.py`, written as JSON, so that no second model is invented.

### 8.1 Edition

`uid` (decimal string or `null` for formats without UIDs), `default`, `hidden`, `ordered` (booleans), `names`
(`[{"name", "language"}]`, the edition title in several languages), `chapters`, `raw`, `extra`, `inMedia`.

- `raw`: for a set with segment links, chapter tracks or chapter commands, its Matroska XML exactly as read
  (D-119). It is written back unchanged and **never interpreted or executed** from the sidecar. Up to 16,777,216
  characters. `null` otherwise.
- `extra`: XML elements the model does not name, as strings, kept verbatim.
- An ordered set keeps its stored order (D-238). The reader's "read-only" state of a set is worked out, not stored.

### 8.2 Chapter

`uid` (decimal string or `null`), `start` and `end` (whole nanoseconds; `end` is `null` when the source states
none), `hidden`, `enabled`, `skipType` (the Matroska ChapterSkipType value,
[RFC 9559](https://www.rfc-editor.org/rfc/rfc9559.html)), `names`, `segmentUid` (32 hex or `null`),
`segmentEditionUid` (decimal string or `null`), `extra`, `children` (nested chapters).

### 8.3 Numbers and references

- Every UID is a **decimal string** of 1 to 20 digits with no leading zero, value 1 to 2^64 - 1. Readers check the
  value, not just the digit count.
- Every time is a **whole number of nanoseconds**, 0 to 2^53 - 1 (about 104 days). Times in the sidecar are never
  rounded: a chapter at 41.174000001 s written to MP4 is rounded inside the MP4 and exact in the sidecar (D-235).
- A **chapter reference** is `{"uid": "..."}` when the chapter has a UID, otherwise
  `{"edition": <index>, "path": [<index>, ...], "start": <ns>}` (the edition's place in `editions`, the chapter's place
  at each level, and its start). A reader matches by path **and** start time, and treats a mismatch as stale for that
  chapter only.
- Limits per entry: 256 editions; 100,000 chapters in all; chapters nest at most 16 deep (`too-deep`). An app whose
  own model holds less (MeedyaMuxer's editor: 8 levels) keeps deeper sets unchanged and read-only.

## 9. Pictures

`pictures[]` says what each picture is; the bytes are an asset.

| Role | Extra members | Notes |
|---|---|---|
| `cover-front` | `variant` | the still front cover; `variant` is `square`, `portrait` or `landscape` |
| `cover-back` | | |
| `cover-other` | `id3Type` | any other ID3 picture type number |
| `cover-animated` | `variant`, `still` | animated cover art (square and portrait, as Apple Music uses), with `still` naming the asset of its still cover, which should also be listed as a `cover-front` |
| `chapter` | `chapter` (required) | one chapter's picture |
| `logo` | | a title or channel logo |
| `fanart` | | background art |
| `thumbnail-sheet` | `grid` (required) | `{"columns", "rows", "intervalNs", "tileWidth", "tileHeight"}` |

Every picture also has `asset` (required), and may have `origin` (`carried` or `kept`: copied byte for byte from a
file; `chosen`; `downloaded`; `grabbed`; `automatic`, as in D-126 and D-127), `description`, and `inMedia`. Unknown
roles are kept and not shown.

## 10. Attachments

`attachments[]`: `role` (`booklet`, `font`, `lyrics`, `nfo`, `cue-sheet`, `other`), `asset` (required), `name` (a
bare file name with the same rules as `media.fileName`), `kind` for text (`lrc`, `ttml`, `nfo-xml`, `cue`, `plain`),
`origin`, `description`, `inMedia`.

## 11. Assets

```json
"sha256:9f86d0...": {"type": "image/jpeg", "bytes": 412883, "width": 1280, "height": 720, "frames": 1,
                     "encoding": "base64", "data": "..."}
```

1. The key is `sha256:` plus the 64 lower-case hex digits of the SHA-256 of the **decoded** bytes (14.1). The
   reader decodes, hashes and refuses the item on a mismatch (`digest-mismatch`). Identical bytes are stored once.
2. `bytes` is the decoded length (1 or more) and must equal it (`size-mismatch`). A reader checks that
   `len(data) == 4 * ceil(bytes / 3)` before decoding anything.
3. `data` is standard base64 ([RFC 4648 section 4](https://www.rfc-editor.org/rfc/rfc4648.html)) with padding, and
   holds **only** the base64 alphabet: no line breaks, no spaces, and **no JSON escapes** (`bad-base64`). This lets a
   reader skip a data string by finding the next `"` without decoding it.
4. `type` is only a claim. The reader tells the real type from the first bytes and refuses a disagreement
   (`type-mismatch`). `width`, `height`, `frames` and `durationNs` are claims too, checked against the header.
5. `external` is **reserved** (section 23). An asset has either `encoding` and `data`, or `external`, never both. A
   1.0 reader treats an `external` asset as unavailable (`external-not-supported`), never follows it, and keeps it
   when writing.

### 11.1 Allowed types (D-257)

| Type | Told by | Size class |
|---|---|---|
| `image/jpeg` | `FF D8 FF` | still |
| `image/png` (also animated PNG) | `89 50 4E 47 0D 0A 1A 0A` | still; animated when the header has an `acTL` chunk with more than one frame |
| `image/webp` | `RIFF`, 4 bytes, `WEBP` | still; animated when the `VP8X` animation flag is set |
| `image/avif` | ISO BMFF `ftyp` naming brand `avif` or `avis` | still; animated for `avis` |
| `image/heic` | `ftyp` naming `heic`, `heix`, `heim`, `heis`, `hevc` or `hevx` | still |
| `image/jxl` | `FF 0A`, or the 12-byte JPEG XL container signature | still |
| `image/gif` | `GIF87a` or `GIF89a`; only with `origin` `carried` or `kept` (D-130) | still; animated with more than one frame |
| `image/tiff` | `II*\0` or `MM\0*`; only `carried` or `kept` | still |
| `image/svg+xml` | XML with an `svg` root; only as the output of the allow-list cleaner (D-132), cleaned again on read; a reader with no such cleaner treats it as unavailable (`svg-not-supported`) | still |
| `video/mp4`, `video/quicktime` | ISO BMFF `ftyp` box at offset 4 (`qt  ` brand: QuickTime) | animated |
| `application/pdf` | `%PDF-` | pdf |
| `font/ttf`, `font/otf`, `font/woff2` | `00 01 00 00` or `true`; `OTTO`; `wOF2` | other |
| `text/plain` (with an attachment `kind`) | strict UTF-8 | other |
| `application/octet-stream` | anything; kept, never interpreted, shown only as size and digest, exported only on request and never made executable | other |

Anything else refuses the item (`type-not-allowed`); the rest of the file still loads. Pictures also go through the
header limits of D-129 before any pixel is decoded (`picture-too-large`).

## 12. Losses and omitted items

- `losses[]`: `{"kind", "detail", "asset", "chapter"}`. `kind` is one of MeedyaMuxer's loss kinds (for example
  `chapter-pictures`, `chapter-sets`, `tag-frames`, `track-text`). It records what the media file lacks, so every app
  knows this entry holds the only copy and must not drop it (D-256).
- `omitted[]`: `{"role", "reason", "type", "bytes", "detail"}`: an item the writer could **not** keep, with the
  reason (`item-too-large`, `file-limit`, `type-not-allowed`). Readers show it: the copy is then not complete.

## 13. Keeping what you do not understand (D-253)

### 13.1 The rule

A reader keeps the **whole** parsed document, not only the members it knows. A writer writes every member it does
not own back as it read it: unknown members inside known objects, unknown sections, unknown roles and kinds, unknown
extensions, and the order of members.

### 13.2 Extensions

Each app owns one key, reverse-domain style: `com.meedyasuite.muxer`, `com.meedyasuite.dl`,
`com.meedyasuite.converter`, `com.meedyasuite.manager`, `com.meedyasuite.player`, `com.meedyasuite.musoviz`,
`com.meedyasuite.netplayer`, `com.meedyasuite.subtitler`, `com.meedyasuite.db`. Others use their own domain. Each
extension is an object with its own `version`. An app writes only its own key, at file level and in the entries it
writes, and never edits another's. Two keys are shared by the whole suite instead of owned by one app:
`com.meedyasuite.analysis` (13.5), written and read through MeedyaSuite-core's shared code by any MeedyaSuite product, and
`com.meedyasuite.display` (13.6), a readable section that any MeedyaSuite product may read and write.

### 13.3 Carrying unknown members across a rewrite

When a writer rebuilds the entry of the media file it saved, it copies the unknown members of each old object to the
new object that has the same key:

| Object | Key |
|---|---|
| entry, `media` | (one each) |
| tag record | `scope` + `name` + `standard` |
| edition | `uid`, or its index when `uid` is `null` |
| chapter | `uid`, or its path when `uid` is `null` |
| picture | `role` + `variant` + `chapter` + `asset` |
| attachment | `role` + `asset` |

An object that no longer exists (the person deleted it) goes, with its unknown members. Unknown members of the entry
itself, unknown sections and other apps' extensions are kept as they were.

### 13.4 Assets

An asset is removed only when no string anywhere in the document, outside `assets` itself, equals its key. Both
values and member **names** count (another program may use a key as a name), and the check is made on the parsed
document, so a key written with JSON escapes still counts. So an asset used by another entry, by an unknown section
or by an extension is always kept.

### 13.5 The chapter-analysis block (D-348, D-388, D-389)

The extension `com.meedyasuite.analysis` of an **entry** holds a short summary of an analysis of the media file (where scenes
change, where the picture is black, where the sound is quiet), so a MeedyaSuite product need not read the whole file again:

```json
"extensions": { "com.meedyasuite.analysis": { "version": 1, "block": "<base64>" } }
```

- `version` is the version of this extension (a whole number); this specification defines 1. A reader that meets a larger one
  keeps the record as it is (13.1) and does not use it.
- `block` is one string of standard base64 (RFC 4648, no line breaks) of at most 262,144 bytes. Inside it are, in this order: a
  magic marker, a block version, the number of the key used, random bytes, the length, the data (compressed, then scrambled with a
  key built into MeedyaSuite products), and last a keyed check over all of it. Only MeedyaSuite-core's shared code makes and opens
  a block; an app that does not carry it keeps the string untouched. A reader that stops unpacking at 4 MiB of data refuses the block
  (`too-large`).
- **What it is and is not.** The data is compressed, scrambled and sealed. That stops other programs and casual readers making
  sense of it and shows damage or editing. It is **not encryption**: the key is inside the products, so a determined person can read
  it. Nothing confidential may ever go in it.
- **What it holds.** Numbers only: the analyser version, the FFmpeg major number, the file's size, fingerprint and duration, track
  numbers, the picture times, scene-change scores, black and quiet stretches with their levels, and the loosest settings the summary
  still answers. No path, file name, language, tag or tool version text (section 20).
- **Which file.** It belongs to the entry that is "same file" for the media file (6.3). A reader also checks the size, fingerprint
  and duration in the block against the file. A block for another version of the file (6.3 rule 3) is not used.
- **Untrusted input (D-257).** A block that passes its check is still untrusted: every number is range-checked before use.
- **Never lost.** A block that cannot be used (a newer version, an unknown key, a failed check, another file) is ignored **and kept**:
  a writer that updates the entry writes it back as it was, and no app deletes or overwrites a block it cannot read. A writer that
  replaces its own readable block changes only this one key of the entry.
- **Switches.** Writing a block is a setting, off by default (18.3). Reading follows the reading setting.

### 13.6 The display section: black bars and picture area (D-461, D-462, D-463)

The extension `com.meedyasuite.display` of an **entry** says which stretches of the video have black bars or a smaller picture
area, so a player can fill its screen. Unlike 13.5 it is plain, readable JSON:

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

- `version`: whole number; this specification defines 1. A larger one is kept as it is and not used (13.1).
- `video`: which video track, counted from 1 among the file's video tracks (1 is the main video). Version 1 writes the main
  video only.
- `stored`: the stored picture size when the section was written. A reader whose file has another stored size uses no run (the
  notes describe another picture) and keeps the section.
- `runs`: at most 10,000, sorted by `start`. Each run has:
  - `start`, `end`: whole nanoseconds of presentation time from the start of the file, as chapter times (8.3);
    `0 <= start < end <= 2^53 - 1`; `end` is the time of the first picture after the run (or the file's duration).
  - `crop`: four whole numbers of stored pixels cut from each side; `left + right < width`, `top + bottom < height`, and at
    least half the picture remains (D-133). Required, except for `source` `afd` when the AFD code does not fix an exact shape
    (for example code 4, "wider than 16:9"); a reader that crops ignores a run without `crop`.
  - `source`, from a fixed list: `detected` (found by a MeedyaSuite picture analysis), `person` (drawn by hand; reserved, not
    written by version 1), `afd`, `dolby-vision-level5`, `mp4-clap`, `mkv-pixelcrop`. An unknown word keeps the run, unused.
  - `confirmed`: true only when a person accepted the run after a before-and-after view (D-133). Version 1 writes `detected`
    runs only when confirmed.
  - `confidence`: whole number 0 to 100. For `detected`, the share of the run's pictures whose own measurement agreed with the
    run's box. For a signal read from the file, 100 ("exactly what the file says", which may still be wrong).
  - `code`: AFD code 0 to 15, only with `source` `afd`.
  - Runs with the same `source` do not overlap; runs of different sources may.
- **What a player does**: use confirmed runs; where none covers a time, it may use read signals; never anything when `stored`
  differs. Unknown members are kept (13.1).
- **Writers**: a writer replaces only a readable version-1 section, keeps runs of sources it did not produce, and keeps (and
  does not write over) a section it cannot read, with reason `display-kept`.
- **Switch** (18.3): "Copy picture-area signals into the .meedyameta file", off by default.
- **Where**: `src/engine/display_section.py` (checking, merging, saving), `src/engine/display_signals.py` (reading signals
  from a file), written through `meedyameta_write.set_display_section`.

## 14. Hashes

1. **Asset key**: SHA-256 of the decoded bytes (section 11).
2. **Fingerprint `sha256-ht4m`**: SHA-256 over the media file's size as an unsigned 64-bit big-endian number,
   followed by the whole file if it is 8 MiB (8,388,608 bytes) or smaller, otherwise its first 4 MiB followed by its
   last 4 MiB. It reads at most 8 MiB, so it is cheap for large files. Values for test patterns are in the vectors'
   `fingerprints` list.
3. **`sha256`**: SHA-256 of the whole media file, optional.
4. **`contentDigest`**: named by its algorithm and compared only between equal names. MeedyaMuxer's current packet
   digest hashes FFmpeg `framemd5` lines, which depend on the FFmpeg version, so it is written as
   `ffmpeg<major>-framemd5-sha256`. A portable algorithm is issue #425.
5. **`integrity.documentDigest`** (optional): `sha256:` plus the SHA-256 of the document without its `integrity`
   member, serialised by the JSON Canonicalization Scheme ([RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html)).
   A mismatch means "edited by hand or damaged": the file is still read under the same rules and Properties says so.
   It is damage detection, not a security control.
6. **Signatures** are reserved and not built (D-258, #421).

All hex is lower case.

## 15. Limits (D-250)

### 15.1 Item and file sizes: settings with a ceiling

The **writer** follows the person's settings, which default to the values below and may be set anywhere from the
lowest value to the ceiling. Every **reader** enforces the ceilings (never its own settings), so a file written by any
conforming app under any setting can be read by every conforming app.

| Limit | Default | Lowest | Ceiling (readers refuse above) |
|---|---|---|---|
| one still picture (decoded) | 32 MiB (33,554,432 bytes) | 1 MiB | 50,000,000 bytes (D-129's picture file limit) |
| one piece of animated art (decoded) | 128 MiB (134,217,728) | 1 MiB | 256 MiB (268,435,456) |
| one PDF booklet (decoded) | 128 MiB (134,217,728) | 1 MiB | 256 MiB (268,435,456) |
| any other item (decoded) | 64 MiB (67,108,864) | 64 KiB | 128 MiB (134,217,728) |
| the whole `.meedyameta` file on disk | 512 MiB (536,870,912) | 16 MiB | 1 GiB (1,073,741,824) |

The schema sets no maximum of its own on an asset's `bytes`; the ceilings in this table are the limit, and an item over
its ceiling refuses only that item. The size class of an asset comes from its real type (11.1). An item over its ceiling is refused (`item-too-large`);
a file over the whole-file ceiling is refused before any byte is parsed (`too-large`).

### 15.2 Fixed limits (not settings)

| Limit | Value |
|---|---|
| everything except asset `data` strings ("the metadata part") | 64 MiB (`metadata-too-large`) |
| entries | 64 (`too-many`) |
| assets | 4,096 (`too-many`) |
| tag records per entry | 50,000; values per record 1,024; text value 65,536 characters; name 256 characters |
| editions per entry | 256; chapters per entry 100,000; chapter nesting 16 |
| pictures per entry | 100,000; attachments per entry 4,096 |
| JSON nesting | 64 |
| `raw` | 16,777,216 characters; each `extra` string 1,048,576 characters |
| integers | -(2^53 - 1) to 2^53 - 1, at most 16 digits |
| UIDs | 1 to 2^64 - 1 |

## 16. Reading safely

1. Open the file relative to the media's folder **without following a symbolic link and without blocking**
   (`O_NOFOLLOW | O_NONBLOCK`), check it is a regular file (a link, FIFO or device is `not-regular-file`), and refuse
   it above the whole-file ceiling from its size. Read at most ceiling + 1 bytes.
2. Apply section 3 while reading: strict UTF-8, no byte-order mark, a linear nesting scan, duplicate keys, numbers.
3. **Stream; never load more than needed.** The reader parses the metadata part into memory (at most 64 MiB) and,
   for each asset `data` string, records only where it starts and how long it is. A reader that only needs tags or
   chapters never reads asset bytes.
4. Check the structure against this specification in code (the schema is the reference; a reader does not need a JSON
   Schema library). A structural fault refuses the file (`schema-violation`).
5. Decode **one asset at a time, only when it is needed**, in chunks, with strict base64, hashing as it goes; then
   tell its type from the first bytes and check its header. Peak memory is the metadata part plus one item.
6. Pixels are decoded only by a bounded picture reader in its own process with a time limit (MeedyaMuxer:
   `ImagePrepare`, D-131). Video and PDF are **never** decoded or drawn in the reader's process.
7. A hostile file must never crash, hang or write anything, and must never cause a network request.

## 17. Writing

### 17.1 Always a full copy (D-249)

An entry is always a **complete** copy of the media file's metadata: every tag, every chapter set, every picture and
item, including what the media file also holds. There is no "only what would be lost" mode. Items over a limit are
listed in `omitted`.

### 17.2 When

When to write is the app's setting. MeedyaMuxer: "For every saved file" (default), "Only when the output cannot hold
something", or "Only when I ask" (D-249). Whatever the choice, what is written is the full copy.

### 17.3 What a writer may change

Only its own media file's entry (6.4), the top-level `generator`, `written` and `schemaVersion` (never lowered), its
own extension keys, assets added for its entry, and assets removed under 13.4. A writer may also **drop `integrity`** when it
rewrites the file, because the digest no longer matches the new text (it may write a fresh one). Everything else is
written back as read.

### 17.4 Atomic write

The manifest is a companion file under the suite's safe-writing standard (specs D-018):
- A **new** manifest: write a temporary file in the same folder, flush it to disk, then publish it with a link or
  rename that **never replaces** an existing file (MeedyaMuxer: `publish_file`, D-147). It is published after the
  media file.
- A **changed** manifest: check that it has not changed since it was read (17.5), write the temporary file, flush,
  then replace it in one step.
- Never write through a symbolic link. Never leave a half-written manifest under the real name.

### 17.5 Someone else changed it meanwhile

Before replacing, the writer compares the file's size and SHA-256 with the bytes it read. If they differ it reads the
file again and repeats its own change on the new copy; if that is not possible it stops and says so. Nothing is
merged silently.

### 17.6 Layout

UTF-8, no byte-order mark, LF line ends. Members in the order of 5.1 with `assets` **last**, and within each asset
`data` last, so a reader that needs only metadata can stop early (readers must not rely on this; a hand-edited file
may differ).

### 17.7 When the whole-file limit is reached

The writer adds items in this order and lists any item that does not fit in `omitted` with reason `file-limit`:
first the metadata, then the items the media file does **not** hold (the only copy), then the items it also holds;
within each group, in document order. The job lists every omitted item the media also lacks as a loss before it runs
(D-113, D-256).

## 18. Which copy wins

### 18.1 Precedence (D-255)

1. For anything the media file holds, **the media file wins** by default.
2. The entry **fills in** only what the media file does not hold or cannot hold.
3. When both hold a value and they **differ**, both are kept and the difference is shown ("differs from the
   .meedyameta file", with both values). Nothing is overwritten in either direction without the person choosing. A
   setting, off by default, "Prefer the .meedyameta file when values differ", exists for people who curate there.
4. A stale entry (6.3 rule 3) contributes nothing until the person attaches it.
5. Never lose the only good copy: no action deletes something only the sidecar holds; a save that would drop it lists
   it as a loss first (D-113).

### 18.2 Between entries

Each entry speaks only for its own media file. A difference between entries is shown (6.5) and never resolved
automatically.

### 18.3 MeedyaMuxer settings ("Sidecar files")

| Setting | Default |
|---|---|
| When to write a .meedyameta file | For every saved file |
| Read .meedyameta files beside media | on |
| Prefer the .meedyameta file when values differ | off |
| Keep a summary of the chapter analysis in the .meedyameta file (13.5; Suggest Chapters) | off |
| Copy picture-area signals into the .meedyameta file (13.6) | off |
| The five size limits of 15.1 | as in 15.1 |
| Also keep chapter pictures inside MKV files (custom tags) | off (D-251) |

## 19. Security rules (D-257)

These are fixed, not settings.

1. **Untrusted input**: every manifest, always; the limits of section 15 and the steps of section 16.
2. **Nothing executes**: no value is ever run, evaluated, used as a format string, regular expression, shell
   argument or template. Saved filter rules in an extension are never run without the person opening and confirming
   them. Matroska chapter commands in `raw` are written back, never executed.
3. **No paths**: version 1.0 refers to no file. `fileName` and attachment `name` are bare names compared with real
   names; any path form refuses the file.
4. **No network**: a URL is stored and shown as text only; nothing is fetched, previewed or made clickable.
5. **Pictures, video, PDF, fonts**: told by their first bytes; header limits before decoding; decoded only in a
   separate bounded process; video and PDF never decoded or drawn in the app or reader process; fonts never installed
   or loaded; SVG only after cleaning.
6. **Display, logs and worker lines**: every string is shown as plain text (SwiftUI `Text(verbatim:)`, never
   Markdown, HTML or a localised key). Newlines, carriage returns, NUL, other control characters and
   bidirectional-override characters are shown as visible escapes. Text from a manifest can never forge a worker line
   or the run's token (D-216). Very long strings are shortened in lists with the full value one click away.
7. **Atomic writes** (17.4) and **no silent merge** (17.5).
8. **Digests**: per-asset SHA-256 is required and checked before any use.

## 20. Privacy

Never written: absolute paths, folder names, user, computer, volume or account names, Keychain items, API keys or
tokens, URLs carrying keys. The chapter-analysis block (13.5) holds numbers only (plus the file's fingerprint) and is written
only when the person turns the setting on; it is compressed and scrambled, which is not secrecy. The display section (13.6) holds whole numbers and words from a fixed list only. Pictures carried byte for byte keep what they hold (a carried cover may hold where a photo
was taken); pictures the person chose are cleaned of location and camera serial numbers (D-127). Recording details kept
under D-032 can be in the file. "Save a copy for sharing" (#418) writes a copy without extensions, recording details,
location in pictures and `source` provenance.

## 21. Reason codes

Readers report these exact codes, so every language's tests compare the same thing.

| Code | Level | Meaning |
|---|---|---|
| `not-regular-file` | file | a link, FIFO, device or folder |
| `too-large` | file | over the whole-file ceiling |
| `metadata-too-large` | file | metadata part over 64 MiB |
| `bom` | file | starts with a byte-order mark |
| `bad-utf8` | file | not UTF-8, or a lone surrogate escape |
| `bad-json` | file | empty, cut off, or otherwise not JSON |
| `duplicate-key` | file | a member name twice in one object |
| `non-finite-number` | file | NaN or Infinity |
| `fraction-number` | file | a decimal point or exponent |
| `integer-too-large` | file | above 2^53 - 1 or more than 16 digits |
| `too-deep` | file | nesting over 64, or chapters over 16 deep |
| `too-many` | file | a count limit of 15.2 |
| `not-meedyameta` | file | not an object, or `format` is not `meedyameta` |
| `schema-violation` | file | any other structural fault |
| `path-in-name` | file | a path form in a file name |
| `newer-major` | read-only | unknown major version |
| `must-understand` | read-only | `mustUnderstand` names something unknown |
| `digest-mismatch` | item | key is not the SHA-256 of the bytes |
| `size-mismatch` | item | `bytes` or the data length disagree |
| `bad-base64` | item | data not plain strict base64 |
| `type-mismatch` | item | claimed type differs from the first bytes |
| `type-not-allowed` | item | not on the allow-list |
| `item-too-large` | item | over its class ceiling |
| `picture-too-large` | item | over D-129's header limits |
| `missing-asset` | item | a reference to an asset the file does not hold |
| `external-not-supported` | item | the reserved external form |
| `svg-cleaned` | item | an SVG used only in cleaned form |
| `svg-not-supported` | item | an SVG and no cleaner |
| `entries-conflict` | note | two entries claim the same file |
| `entries-differ` | note | entries for files of the same name differ (6.5) |
| `name-differs` | note | the same file under another name |

## 22. Test vectors and conformance (D-252)

[`tests/vectors/meedyameta/`](../../tests/vectors/meedyameta/index.json) holds the shared vectors: `valid/` and
`hostile/` files with the expected outcome and reason of each in `index.json`; `generated` cases a test must build
itself (oversized files, FIFOs, links), because storing them would make the repository large; `matching` cases for
section 6.3; and `fingerprints` for 14.2. They are produced by `make_vectors.py` and checked against the schema by
`tools/check_meedyameta_vectors.py`. A reader in any language conforms when it gives every expected outcome and
reason, keeps every unknown member of `v04-future-minor` across a rewrite, and passes its own hostile and fuzz tests.

## 23. Reserved for later

- **External folder** for large items (`assets[...].external`, #423): a minor version, with its own security rules.
- **Signatures** (#421).
- A **portable content digest** (#425).
- No compression inside the format, now or later without a new major version: there is no decompression bomb at
  the file level. The one exception is the chapter-analysis block (13.5, D-388), which is compressed inside a sealed block of
  at most 256 KiB that a reader stops unpacking at 4 MiB; the format itself, its strings and its assets are never compressed.

## 24. References

[RFC 8259](https://www.rfc-editor.org/rfc/rfc8259.html) (JSON), [RFC 3629](https://www.rfc-editor.org/rfc/rfc3629.html)
(UTF-8), [RFC 4648](https://www.rfc-editor.org/rfc/rfc4648.html) (base64),
[RFC 8785](https://www.rfc-editor.org/rfc/rfc8785.html) (JSON canonical form),
[RFC 7515](https://www.rfc-editor.org/rfc/rfc7515.html) (`crit`), [RFC 5646](https://www.rfc-editor.org/rfc/rfc5646.html)
(language tags), [RFC 9559](https://www.rfc-editor.org/rfc/rfc9559.html) (Matroska),
[UAX #15](https://unicode.org/reports/tr15/) (Unicode normalisation),
[JSON Schema 2020-12](https://json-schema.org/draft/2020-12), [RFC 6838](https://www.rfc-editor.org/rfc/rfc6838.html)
(media types). All are listed in [../code-reference-links.md](../code-reference-links.md).
