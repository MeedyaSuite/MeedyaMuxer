# Plan: picture size limits, accepted picture formats and conversion (cover art and chapter pictures)

**Terminal status (3 December 2026): shipped, with one gap. Packages IL1 to IL8 are built and released in v0.21.0 build 68 (source commit `a195d77`, D-129 to D-133); the macOS 13 measurements (IL0) are still open as issue #283, and the click-through as #286.**


Written 3 December 2026 by the planner (Opus, high effort) for the owner's request of the same day. Analysis and
design only: nothing here is built. Branch `feature/audio-formats`. Read with
[chapter-pictures-and-language-tags.md](chapter-pictures-and-language-tags.md) (sections 4 and 11) and decisions
D-113, D-114, D-119 to D-128. Section 4 is a platform-neutral **image rules** specification for the other MeedyaSuite
apps; section 13 holds generic texts for their trackers (not posted).

The owner's request, in short:

1. **Limit picture sizes so that reading a picture cannot run the Mac short of memory.** A 16000 by 16000 pixel
   transparent PNG used about 3.3 GB, because it was flattened before it was scaled. Cover art at most **5000 pixels**
   on the longest side; chapter pictures at most **2160 pixels** on the longest side; any shape, the shape kept.
2. **Accept only still pictures in seven formats:** PNG, JPEG, SVG (made safe first), AVIF, HEIC, JPEG XL and WebP.
   Refuse everything else, and say what happens to moving pictures (animated WebP, AVIF and PNG) and to HEIC files
   that hold several pictures.
3. **Convert inside the app** when the output cannot hold the picture's format, to a format it can hold, at the
   largest allowed size, shape kept, and perhaps remove black bars (letterbox or pillarbox).
4. **Write the rules so that MeedyaConverter and the other MeedyaSuite apps can adopt them.**
5. (Added later the same day) **Can an SVG keep the parts that only animate it** when it is made safe? Answered in
   section 6.4.

---

## 0. Words used here

- **Cover art:** the one picture that stands for a whole file (a film poster, an album cover). In MP4 it is the `covr`
  item; in MKV an attached file named `cover.jpg`; in MP3 an `APIC` frame; in FLAC a picture block.
- **Chapter picture:** a picture that belongs to one chapter (D-126). Not cover art.
- **Longest side:** the larger of a picture's width and height, in pixels. "At most 2160 on the longest side" turns a
  3840 by 2160 picture into 2160 by 1215, and a 1000 by 3000 picture into 720 by 2160.
- **Decode:** turn the compressed file into a grid of pixels in memory. A 16000 by 16000 picture with transparency
  needs 16000 × 16000 × 4 bytes = 1 GB for one copy of its pixels; every extra copy (a background, a filter step) adds
  another gigabyte. That is where the 3.3 GB came from.
- **Decode-time downscale:** asking the decoder for a smaller picture, so that the full-size grid never exists. Apple's
  ImageIO does this through its "thumbnail" call (`CGImageSourceCreateThumbnailAtIndex` with a largest size).
- **Header-first check:** reading only the first bytes of a file, where the format says how wide and tall it is,
  before any decoding. Refusing an over-large picture at this point costs almost nothing.
- **Flatten:** paint a picture with transparency onto a solid background (black here, D-127), because JPEG has no
  transparency.
- **Letterbox / pillarbox:** black bars above and below (letterbox) or left and right (pillarbox) a picture, left over
  from fitting a wide film into a narrower frame or the other way round.
- **SVG:** a picture written as text (XML) that describes shapes. It can also hold scripts, links to other files and
  web addresses, and animation, which is why it must be made safe first.
- **ImagePrepare:** the small Swift program this plan adds to the app (section 5.1), which does all picture decoding.

---

## 1. Facts established (3 December 2026, with sources)

Tools on this Mac: macOS 27.2.1 (build 26B131), FFmpeg and FFprobe 9.0.2 (Homebrew, no `libjxl`, no `libwebp`
encoder), `sips`, Swift with ImageIO, CoreGraphics, AppKit and AVFoundation, MKVToolNix 103.0 (`mkvmerge`; the app
bundles 104.0, which CP0 measured to behave the same for attachments), `rsvg-convert`, `cwebp`, `img2webp`,
`avifenc`, `heif-enc`, ImageMagick and `exiftool` (only to make test pictures). All pictures were generated; the JPEG XL
pictures are generated test files from the FFmpeg-complete staging folder (`accept-jxl-*.jxl`), because no JPEG XL
encoder is installed. No owner media was touched and the app was not launched. The scratch programs (`probe.swift`,
`svgns.swift`, `artwork.swift`, `types.swift`) are in the session scratch folder and are not committed.

### 1.1 What the two pages the owner named actually say

- **Apple TN2174** ("Final Cut Pro X – Metadata in MP4", revision 2013-12-18) is about metadata keys that Final Cut
  Pro X writes into MP4. It says **nothing about cover art, `covr`, chapter pictures, picture formats or picture
  sizes**, and it does not name M4A, M4B or MOV. Its only chapter content is **text** chapter markers ("stores text
  chapter markers in an MP4 file as a disabled text track, with a track reference that identifies the track as a
  chapter marker track"; text formatting is ignored). Its only picture entry is the 3GPP user-data key `thmb`
  ("Thumbnail image of the media", type "custom", no format or size given).
- **Wikipedia, "MP4 file format"** says audiobook and podcast files "contain metadata including chapter markers,
  images, and hyperlinks" and "can use the extension .m4a, but more commonly use the .m4b". It does **not** mention
  `covr`, cover art, chapter picture formats, picture sizes or `.mov`.
- So **neither page sets a format or a size limit**. The formats and sizes below come from measurement and from these
  other sources, read the same day:
  - **Matroska attachments** (matroska.org, "Attachments"): "Only JPEG and PNG image formats SHOULD be used for cover
    art pictures." Names `cover.(jpg|png)` (portrait or square), `small_cover.(jpg|png)`, `cover_land.(jpg|png)`,
    `small_cover_land.(jpg|png)`, case-sensitive. The normal cover "SHOULD be 600 pixels on the smallest side", the
    small one 120. (Plan 1.3 of the chapter-pictures plan quoted the RFC 9559 form of the same names.)
  - **FLAC, RFC 9639 section 8.8** (picture block): the media type is any RFC 2046 type or `-->` for a link; width,
    height and colour fields are "for informational purposes only"; "the total metadata block size cannot exceed ...
    16 MiB". Picture type 1 is a 32 by 32 PNG file icon. A link "MUST obtain explicit user approval" before fetching.
  - **ID3v2.3, section 4.15** (`APIC`): "The 'image/png' or 'image/jpeg' picture format should be used when
    interoperability is wanted"; type $01 is a 32 by 32 PNG icon; no size limit on the picture; the whole tag is
    limited to 256 MB.
  - **Xiph, VorbisComment** (Ogg Vorbis and Opus): pictures go in a `METADATA_BLOCK_PICTURE` comment, base64 of the
    FLAC picture block; "Picture data should be stored in PNG or JPEG formats"; a large comment header "may break the
    playback on hardware players".
  - **Apple Podcasts** artwork pages: chapter art "3000 pixels x 3000 pixels", "PNG or JPG", "cannot contain
    transparency and should not contain an alpha channel"; episode art 1400 by 1400 to 3000 by 3000, PNG or JPG. These
    are Apple's upload rules for its podcast service, not limits of the MP4 format.

### 1.2 Which of the seven formats this Mac can read

| Format | ImageIO (Apple's picture reader) | `sips` | FFmpeg 9.0.2 |
| --- | --- | --- | --- |
| PNG (and APNG) | yes; APNG reports 5 frames | yes | yes (`png`, `apng`) |
| JPEG | yes; CMYK reported as CMYK with "Generic CMYK Profile" | yes | yes (`mjpeg`) |
| HEIC | yes, whole picture, 10-bit kept until the 8-bit drawing | yes | yes: the grid is put back together (1600 × 900 out), but no colour conversion (CP0) |
| AVIF | yes, still (`public.avif`) and animated (`public.avis`, 5 frames) | still yes; **animated AVIF crashes `sips -g`** (`NSInvalidArgumentException`, "object cannot be nil (key: format)") | yes (`libdav1d`) |
| WebP | yes, still and animated (3 frames); **refuses a 16000 × 16000 WebP outright** (no size, no picture), reads 16000 × 9000 | yes | yes (`webp`, `webp_anim`) |
| JPEG XL | yes (`public.jpeg-xl`); an animated test file reports **1 frame** | yes (read only) | **no decoder** ("no decoder found for: jpegxl"; this FFmpeg has no `libjxl`) |
| SVG | **no** (no type, no picture) | no | no |
| SVG via AppKit `NSImage` | **yes** on this Mac (`NSImage.imageTypes` lists `public.svg-image`; rendered through Apple's private CoreSVG) | | |

- The list of types ImageIO reads can be asked at run time (`CGImageSourceCopyTypeIdentifiers()`); on this Mac it
  includes `public.avif`, `public.avis`, `public.jpeg-xl`, `org.webmproject.webp`, `public.heic`, `public.heics`,
  `public.heif`, `public.png`, `public.jpeg`, `com.compuserve.gif`.
- **macOS 13 against 26 and later: NOT measured** (no macOS 13 machine). The app's minimum is macOS 13.0
  (`BuildApp.command`, `LSMinimumSystemVersion`). From Apple's release history, not checked here: WebP from macOS 11,
  HEIC from macOS 10.13, AVIF from macOS 13, JPEG XL from macOS 14; NSImage SVG support on macOS 13 is not known. The
  design therefore never assumes a format: ImagePrepare asks ImageIO's type list and `NSImage.imageTypes` at run time
  and the app refuses a format the running macOS cannot read, naming it (section 5.4). Measuring on macOS 13 is
  package IL0 and human-list item H9.
- ImageIO also reads PDF, TIFF, BMP, GIF, PSD and camera RAW files. It must therefore never be the gate: the app
  checks the format itself (by the file's first bytes) before ImageIO sees it.

### 1.3 Memory: what each way of shrinking a 16000 × 16000 transparent PNG costs

Peak memory measured with `/usr/bin/time -l` (maximum resident set size), same file (1 MB PNG, 16000 × 16000, RGBA):

| Route | Peak memory | Result |
| --- | --- | --- |
| B. FFmpeg, flatten **then** scale (the old code, before `f301f38`) | **3151 MB** | 1920 × 1920 (reproduces the owner's 3.3 GB) |
| A. FFmpeg, scale then flatten (the code today, `_still_filter`) | 1177 MB | 1920 × 1920 (the full 1 GB decode remains) |
| C. `sips -Z 2160` to JPEG (the code today for pictures without transparency) | 1025 MB | 2160 × 2160 |
| D. `sips -g` header only | 9 MB | size and transparency |
| E. ImageIO header only (`CGImageSourceCopyPropertiesAtIndex`) | 11 MB | size, transparency, orientation, colour model |
| **F. ImageIO decode-time downscale to 2160, flatten onto black in sRGB, JPEG** | **132 MB** | 2160 × 2160 |
| **G. the same to 5000** | **515 MB** | 5000 × 5000 |

Other formats, 16000 × 9000 picture (144 million pixels), shrinking to 2160:

| File | `sips -Z 2160` | ImageIO downscale 2160 | ImageIO 5000 | FFmpeg `scale` |
| --- | --- | --- | --- | --- |
| JPEG | 95 MB | 100 MB | 349 MB | 264 MB |
| HEIC | 1142 MB | **55 MB** | 187 MB | 36 MB |
| WebP | 591 MB | 583 MB (WebP is decoded at full size first) | 660 MB | 266 MB |
| AVIF 16000 × 16000 with transparency | | **100 MB** | | |

- So ImageIO's decode-time downscale bounds memory for PNG, JPEG, HEIC and AVIF to the size of the **output**, not of
  the source. WebP is the exception: ImageIO decodes it whole (about 4 bytes a pixel), and refuses it entirely at
  16000 × 16000. FFmpeg decodes that 16000 × 16000 WebP with 1131 MB.
- JPEG XL could not be measured at a large size (no encoder). Until it is (IL0), it is treated like WebP: decoded
  whole.
- The header-first check costs about 10 MB whatever the size the header claims, so an over-large picture is refused
  before any decoding.

### 1.4 Moving pictures and files with several pictures

- ImageIO reports the frame count: animated GIF 3, APNG 5, animated WebP 3, animated AVIF (`public.avis`) 5, a HEIC
  made of three pictures 3. The decode-time downscale of index 0 gives the first frame in each case.
- An animated JPEG XL test file reports 1 frame in ImageIO (its animation is not exposed), so the first frame is what
  ImageIO gives anyway.
- `sips` crashes on animated AVIF (above), which is one more reason to stop using `sips` for picture files.

### 1.5 Turned pictures, CMYK, wide colour

- A JPEG with EXIF orientation 6 ("turn 90° clockwise"), 1600 × 900 stored: ImageIO's downscale with
  `kCGImageSourceCreateThumbnailWithTransform` gives **900 × 1600**, turned correctly. `sips` converting it to JPEG
  keeps the pixels 1600 × 900 **and copies the orientation tag**, so the result depends on the reader (the code today
  sends turned JPEGs to FFmpeg for that reason).
- A CMYK JPEG (made by ImageMagick without a profile): ImageIO treats it with "Generic CMYK Profile" and returns sRGB
  pixels; the average colour moved from (42, 17, 42)% to (40, 21, 30)%. FFmpeg's plain decode gave (41, 17, 41)%. A
  CMYK picture without its own profile cannot be converted exactly by anyone; with an embedded profile ImageIO uses
  it. Not measured: a CMYK JPEG with an embedded profile, and Display P3 or 16-bit PNG through ImageIO (issue #277 is
  already open for wide-colour PNG).
- ImageIO keeps a 10-bit HEIC or AVIF as 10-bit until it is drawn into the 8-bit sRGB canvas; drawing converts the
  colour space (CoreGraphics colour matching). Not measured: HDR stills (PQ or HLG AVIF, HEIC with a gain map).

### 1.6 SVG: what macOS renders, and what it fetches

Eleven generated SVGs were rendered with `NSImage` (AppKit, CoreSVG) and with `rsvg-convert` (librsvg, Homebrew only,
not part of macOS), with a local web server logging every request:

| SVG holds | NSImage (CoreSVG) | rsvg-convert |
| --- | --- | --- |
| plain shapes | rendered | rendered |
| `<image href="http://127.0.0.1:8765/x.png">` | **not fetched** (no request logged); a **red "broken picture" cross** is drawn in its place | not fetched; left blank |
| `<image xlink:href="local.png">` (a file beside the SVG) | not read; the same red cross | **read and drawn** (a file beside the SVG ends up inside the picture) |
| `<style>@import url(http://...)` and `fill:url(http://...)` | not fetched; the shape is drawn black | not fetched |
| `<script>` and an `onload` handler that would fetch | not run, nothing fetched | not run |
| `<!DOCTYPE>` with an external entity (`file:///etc/hosts`) and nested entities | **nothing drawn** (empty, transparent) | refused: "Entity 'x' not defined" |
| `<foreignObject>` with HTML inside | nothing drawn | nothing drawn |
| `width="100000" height="100000"` | size reported as 100000 × 100000; drawing it into a 200 × 150 canvas used 24 MB (vector, drawn at the size asked for) | refuses above 32767 pixels at its own size |
| `data:image/png;base64,...` picture inside | **decoded and drawn** | decoded and drawn |
| SMIL `<animate>` (blue to red over 2 s, `fill="freeze"`) | the **starting state** (blue) | the starting state |
| CSS `@keyframes` animation | the starting state | the starting state |

- So CoreSVG on this Mac fetches nothing from the network and reads no other file, does not run scripts, and refuses
  documents with entity declarations. It does decode pictures embedded as `data:` addresses, so a picture hidden
  inside an SVG must pass the same size checks as any other picture.
- Not measured: the same on macOS 13 (IL0); WebKit (not needed, section 6); QuickLook (`qlmanage`) was not used.

### 1.7 Black bars

FFmpeg's `cropdetect` filter (`limit=24`, `round=2`, `skip=0`, three copies of the still) on generated stills:

| Still | Found |
| --- | --- |
| 1920 × 1080 with 140-pixel bars above and below | `crop=1920:800:0:140` (correct) |
| 1920 × 1080 with 240-pixel bars left and right | `crop=1440:1080:240:0` (correct) |
| the letterbox one with film grain, saved as JPEG | `crop=1920:800:0:140` (correct) |
| **a dark scene** (grey 16 of 255 all over, one white box in the middle) | **`crop=320:200:800:300`**: it would cut the picture down to the white box |

So detection works for real bars and is **wrong for dark pictures**. Cropping must never happen without the person
seeing it (section 2, S7).

### 1.8 Cover art: what each container takes (written by FFmpeg 9.0.2 or the app, read by FFprobe and Apple's reader)

400 × 225 cover pictures in five formats, written with `ffmpeg -map 0 -map 1 -c copy -disposition:v:0 attached_pic`
unless the row says otherwise; "Apple" is AVFoundation's `commonKeyArtwork`:

| Output | JPEG | PNG | BMP | WebP | GIF |
| --- | --- | --- | --- | --- | --- |
| M4A (`covr`) | written; Apple: JPEG | written; Apple: PNG | written; Apple: BMP | **FFmpeg refuses** ("Could not find tag for codec webp") | FFmpeg refuses |
| MOV, FFmpeg's writer | **written without the cover**: no `covr`, nothing for FFprobe or Apple (silent drop) | same | same | refused | refused |
| MOV, the app's own `covr` writer (`library_metadata.write_mp4_covers`) | Apple: JPEG | Apple: PNG | Apple: BMP | the app's writer refuses ("must be JPEG, PNG or BMP") | refused |
| MP3 (`APIC`) | Apple: JPEG | Apple: PNG | Apple: BMP | written; Apple returns the bytes with **no type** | Apple: GIF |
| FLAC (picture block) | written, FFprobe reads it; **Apple's reader finds no artwork in FLAC at all** | same | same | written | FFmpeg refuses ("GIF image support is not implemented") |
| Ogg Opus | **FFmpeg refuses** any picture stream ("Unsupported codec id") | | | | |
| Ogg Opus, `METADATA_BLOCK_PICTURE` given as a comment (`-metadata`) | **written, and FFprobe reads it back as a cover picture** (`mjpeg`, attached_pic) | | | | |
| MKV, attachment `cover.jpg` / `cover.png` (`mkvmerge`) | FFprobe: cover picture | FFprobe: cover picture | | `cover.webp`: FFprobe sees a **plain attachment, not a cover** | |
| WebM | `mkvmerge --webm` accepted an attachment, but the file then identifies as Matroska (also CP0 with 104.0): WebM has no attachments | | | | |

Chapter pictures (D-126, CP0): JPEG in a hidden picture track in MP4, M4A, M4B, M4V and MOV (Apple returns the exact
bytes; the track's size is the largest picture's width and height, `chapter_mp4.plan_all`); JPEG in `APIC` inside
`CHAP` in MP3 (ID3v2.3, D-128); not stored in MKV, WebM, FLAC or Ogg.

### 1.9 Sources compared with the measurements

- No source sets a size limit for `covr` or for chapter pictures; Apple's podcast pages give 3000 × 3000 as a target
  for uploads. The owner's 5000 and 2160 are the app's own limits, for memory and file size, not format limits.
- Matroska's "JPEG and PNG only" matches FFmpeg: a WebP attachment is not taken as a cover.
- ID3's "image/png or image/jpeg for interoperability" matches Apple's reader: WebP comes back with no type.
- FLAC's 16 MiB block limit is a hard ceiling for a FLAC cover; Ogg's advice against large comment headers argues for
  keeping Ogg covers small.
- `covr` holds JPEG, PNG and BMP (the app's `COVER_TYPES` 13, 14 and 27, matching Apple's reader).

### 1.10 Where pictures enter the app today

| Way in | Code | Today's checks |
| --- | --- | --- |
| Chapter picture chosen by the person | `ChapterPictures.swift` `chooseImage` (open panel: JPEG, PNG, HEIC, TIFF, WebP), worker `--chapter-picture` → `chapter_files.picture_job` → `chapter_pictures.convert_image` | 50 MB, 16000 px per side (from `sips -g`), JPEG kept as given when within 1920 (video) or 3000 (sound) px and 2 MB; otherwise `sips` or FFmpeg (transparency, EXIF turn) |
| Chapter picture from a frame | `chapter_pictures.grab_frame`, `first_frames` | 1280 px, HDR refused without `zscale`, Dolby Vision 5 refused |
| Chapter pictures already in a file | `chapter_pictures.store` origin `kept` | JPEG or PNG of any size up to 256 MB, kept byte for byte |
| Cover chosen in the library package flow | `remux_helper` "Choose Artwork" dialogs, `library_metadata.local_artwork` (sibling `.jpg`/`.png`), `library_metadata.catalog_artwork` (download, 16 MB, JPEG or PNG) | JPEG or PNG by first bytes; **no pixel limit**, no decoding (bytes copied) |
| Front cover written into MP4/MOV | `library_metadata.packaged_items` → `with_front_cover` | JPEG or PNG only |
| Covers carried by a remux | `remux_helper` (`covers`, `PICTURE_TYPES`, `-attach` for MKV), `check_mux_compatibility` | MP4 and MOV refuse a cover that is not JPEG, PNG or BMP ("These tracks cannot be kept in MP4") |
| Covers in audio exports | `audio_export.command` | first cover copied as it is; FLAC and Ogg drop the cover ("cover art" left out) |

Cover bytes are copied, never decoded, so covers have no memory problem today; they have no size limit either.

---

## 2. Settled from recorded decisions and the owner's principles (not asked)

- **S1. The limits.** Cover art at most 5000 px on the longest side; chapter pictures at most 2160 px on the longest
  side, for every output (this replaces D-127's 1920 for files with video and 3000 for sound-only files; Apple's
  podcast template of 3000 is an upload target, not a format rule, section 1.9). Shape always kept; never enlarged,
  stretched or cropped without the person's say-so. Source: the owner's request.
- **S2. Limits are settings with the owner's numbers as defaults and ceilings.** Settings, Pictures: "Largest cover
  picture" (default 5000, from 600 to 5000) and "Largest chapter picture" (default 2160, from 640 to 2160). The person
  using the app may lower them; raising them above the owner's numbers is not offered, because the numbers are memory
  safety limits; changing a ceiling is a code change with a new decision. Frame grabs stay at 1280 (D-127, within the
  limit), capped by the setting if it is set lower. Source: "preferences become settings with the safe default".
- **S3. Safety limits are not settings:** a picture file over 50 MB (D-127), wider or taller than 16384 px, or over
  268 million pixels (16384 × 16384) is refused at the header-first check, before decoding. WebP, and JPEG XL until
  IL0 measures it, are decoded whole by ImageIO, so for those the limit is 150 million pixels (measured: 583 MB at
  144 million). SVG: file at most 5 MB, at most 10000 elements, nesting at most 64 deep, each embedded picture at most
  20 million pixels. Source: section 1.3; "never lose the only good copy" does not apply (nothing is written), and a
  plain refusal changes nothing.
- **S4. One reader for picture files: ImagePrepare (ImageIO and, for SVG, AppKit), in its own process.** `sips` and
  FFmpeg are no longer used to read picture files (FFmpeg still grabs frames from video). Reasons: bounded memory
  (1.3), correct EXIF turning, colour conversion and HEIC grids (1.2, 1.5), `sips` crashes (1.4), FFmpeg has no JPEG
  XL (1.2). A separate process means a decoder fault or a hang (picture decoders are a common target for crafted
  files) ends only that process: the worker reports "This picture could not be read" and changes nothing.
- **S5. Accepted inputs, and moving pictures.** Exactly PNG, JPEG, SVG, AVIF, HEIC (and HEIF), JPEG XL and WebP, told
  apart by their first bytes, not their name. A moving picture in one of these formats (APNG, animated WebP, animated
  AVIF, animated JPEG XL, a HEIC sequence) is accepted and **its first frame is used**, with the line "This is a moving
  picture; only its first frame is used." in the picture's details; a HEIC holding several pictures uses its
  **primary** picture (the one Photos shows). Everything else is refused with the list of accepted formats: GIF
  (including still GIF), TIFF, BMP, PDF, PSD, camera RAW, ICO, video files and anything unknown. Source: the owner's
  list; first frame because every viewer shows the first frame as the still, so it is what the person saw when they
  chose it ("sensible and user-friendly"); refusing would make the person convert it elsewhere to the same result.
- **S6. What is kept as it is, and what is converted.**
  - A picture already in a file (a carried cover, a kept chapter picture) is copied **byte for byte**, whatever its
    size, when the output holds its format: copying needs no decoding, so there is no memory risk, and changing it
    would change data the person did not ask to change (D-113, "change nothing").
  - A new picture (chosen, dropped, downloaded, found beside the file) is kept byte for byte when it is already in a
    format the output holds and within the limits (JPEG for chapter pictures as D-127 says; JPEG or PNG for covers);
    otherwise it is converted **once** to JPEG, sRGB, baseline, quality 90, transparency flattened onto black (D-127),
    EXIF turn applied, at most the limit on the longest side.
  - A carried cover in a format the output cannot hold (WebP or GIF in MKV going to MP4 or MOV; WebP going to MKV
    where FFmpeg would not see it as a cover) is converted to JPEG at most 5000 px and is a **loss item** of kind
    `cover-converted` (cosmetic), shown and approved before the job like every other detail (D-113). Today such a
    remux is refused outright; after this it runs, with the item shown.
  - Library sidecar files (poster, fanart, logo copied into the package folder) are copied byte for byte as today:
    they are never decoded, so they carry no memory risk.
- **S7. Black bars are removed only when the person asks, after seeing the result.** The app offers "Remove Black
  Bars…" for a picture where it finds bars on two opposite sides, shows before and after, and does nothing by itself.
  A setting "Offer to remove black bars" (on) only controls the offer. Source: D-127 rules out cropping without a
  request; the dark-scene measurement (1.7) shows automatic cropping would damage pictures.
- **S8. SVG is accepted only after it is made safe, and refused when it reaches outside itself** (section 6). Source:
  the owner's request ("sanitised for security"); refusing a link is safer and clearer than rendering a red cross.
- **S9. New pictures carry no location.** Converted pictures carry no EXIF at all (ImageIO writes only the pixels and
  the sRGB profile). For a JPEG kept byte for byte, see owner question Q2.
- **S10. Conversion of a picture the person chose is not a loss item.** Nothing in the file is lost; the picture's
  details say what was done ("Converted from WebP to JPEG", "Scaled down from 16000 × 16000 to 2160 × 2160",
  "Transparency filled with black", "Turned as its camera said") and the Run Log repeats it. Loss items are for
  details the file had (D-113).
- **S11. The rules live in one place** (section 4), written for every MeedyaSuite app; this app's code names the rule
  numbers in comments.

---

## 3. Owner questions (only where principles clash)

### Q1. Does "2160 pixels on the longest side" mean the longest side, or a 4K UHD frame (3840 × 2160)?

- **Background:** the request says chapter pictures may be at most 2160 pixels on the longest side, "4K UHD, any
  aspect ratio". A 4K UHD picture is 3840 pixels wide and 2160 tall, so its longest side is 3840. The two readings
  differ for every wide picture.
- **(a) The longest side is at most 2160** (as written). A 16:9 chapter picture becomes at most 2160 × 1215; a square
  one 2160 × 2160; a tall one 1215 × 2160. Smaller files (a photograph at 2160 × 1215 is about 0.5 to 1 MB as JPEG,
  section 11 of the chapter-pictures plan).
- **(b) The picture fits inside 3840 × 2160** (or 2160 × 3840 when tall). A 16:9 picture keeps full 4K size: about
  four times the pixels and two to four times the bytes of (a), on every chapter.
- **Recommendation: (a)**, as written: chapter pictures are shown small (a chapter list, a lock screen), Apple's own
  chapter art template is 3000 square, and (a) keeps 100 chapters well under the 50 MB warning. The plan is written
  for (a); (b) changes one constant and the help text.

### Q2. Should a JPEG the person chooses keep its camera details and location, or should they be removed?

- **Background:** a JPEG within the limits is stored exactly as given (D-127), including its EXIF block, which can
  hold the place it was taken (GPS), the camera's serial number and the date. Inside a film or audiobook that may later
  be shared, that is a privacy risk the person may not know about. Removing the EXIF block does not touch the pixels
  (the JPEG's picture data is unchanged; only one header block goes), but the picture is then no longer byte for byte
  what was chosen.
- **Principles that clash:** "change nothing the person did not ask for" against keeping people's private details
  safe.
- **(a) Remove location and camera serial number from chosen JPEGs by default**, keep the rest of the EXIF and the
  colour profile, and say so in the picture's details ("Location removed"); a setting "Keep location in pictures"
  (off) restores the old behaviour.
- **(b) Keep everything** (today's behaviour) and show "This picture holds the place it was taken" in its details.
- **Recommendation: (a).** The person chose a picture, not its metadata; pictures already in a file are never touched
  either way.

Everything else in this plan is settled in section 2. The SVG animation question is answered in section 6.4 (no
decision needed: what survives in a still picture is the same whichever way it is answered).

---

## 4. Image rules: a platform-neutral specification for MeedyaSuite apps

Version 1.0, 3 December 2026. Rules are numbered **IR-n** so that code, tests and other repositories can cite them.
"MUST", "SHOULD" and "MAY" as in RFC 2119. Numbers in brackets are the defaults; an app MAY make a limit a setting
that only lowers it.

### IR-1 Roles and size limits
- Cover art: longest side at most **5000 px**. Chapter pictures: longest side at most **2160 px** (subject to Q1).
  Other roles (thumbnails, posters in a library, preview strips) SHOULD declare their own limit in the app's
  documentation.
- Shape is kept: scale by one factor, round each side to the nearest whole pixel (at least 1). Never enlarge, stretch
  or pad.

### IR-2 Accepted inputs
- Still pictures in PNG, JPEG, SVG, AVIF, HEIC/HEIF, JPEG XL and WebP, identified by content (first bytes), never by
  file name or MIME type alone:
  - PNG `89 50 4E 47 0D 0A 1A 0A`; JPEG `FF D8 FF`; WebP `RIFF....WEBP`; JPEG XL `FF 0A` (bare) or
    `00 00 00 0C 4A 58 4C 20 0D 0A 87 0A` (container); AVIF and HEIC: an ISO `ftyp` box whose brands include `avif`,
    `avis` (AVIF) or `heic`, `heix`, `heim`, `heis`, `hevc`, `hevx`, `mif1`, `msf1` (HEIF family; `mif1` alone is
    decided by the decoder's reported type); SVG: text (UTF-8, optional BOM and XML declaration) whose root element is
    `svg` in the SVG namespace, or a gzip file whose content is that (`.svgz`) MUST be refused unless the app
    decompresses with the same size limits.
- Everything else MUST be refused with the list of accepted formats (GIF, TIFF, BMP, PDF, PSD, camera RAW, ICO,
  video). A carried picture already inside a media file is not an "input" and follows IR-8.
- A format the running system cannot decode MUST be refused by name, saying which system version can (ask the
  decoder for its list at run time; never assume).

### IR-3 Moving pictures and several pictures
- APNG, animated WebP, animated AVIF (`avis`), animated JPEG XL and HEIF sequences: use the **first frame**, and say so.
- A HEIF file with several still pictures: use the **primary** picture.
- Never store an animation as cover art or a chapter picture.

### IR-4 Safety limits (checked before decoding)
- File size at most **50 MB** (SVG: **5 MB**).
- From the header only: width and height each at most **16384**, width × height at most **268,435,456**.
- Formats the decoder cannot shrink while decoding (WebP; JPEG XL until measured; any decoder that offers no
  decode-time downscale): at most **150,000,000** pixels.
- A header that cannot be read, a size of 0, or a size that disagrees with the decoded picture MUST stop the
  operation with "This picture is damaged or not what it claims to be."
- Decoding MUST run with a time limit (**60 s**) and SHOULD run in a separate process, so that a decoder fault, hang or
  memory blow-up does not take the app down. An over-limit picture MUST be refused, not partly decoded.

### IR-5 Memory bound
- Decode straight to the target size (decode-time downscale: ImageIO thumbnail with a largest size; libjpeg DCT
  scaling; libvips shrink-on-load; Android `inSampleSize`; Windows WIC scaler before the frame is copied), then do
  every other step (turning, flattening, colour conversion, cropping) on the small picture.
- Never flatten, convert or copy the full-size picture. Peak memory SHOULD stay under **4 × target width × target
  height × 4 bytes + 100 MB** for formats with decode-time downscale (measured on macOS: 132 MB for 2160, 515 MB for
  5000, from a 16000 × 16000 PNG).

### IR-6 Orientation
- Apply the EXIF (or HEIF `irot`/`imir`) orientation once, while decoding, and write the result with no orientation
  tag (or orientation 1).

### IR-7 Colour
- Output is 8-bit sRGB with the sRGB profile embedded. Convert from the embedded profile (Display P3, Adobe RGB,
  16-bit, 10-bit HEIC or AVIF) with the platform's colour management.
- CMYK and YCCK JPEG: convert with the embedded profile; without one, use the platform's generic CMYK profile and say
  "This CMYK picture has no colour profile, so its colours may be slightly off."
- Greyscale stays greyscale only when stored byte for byte; a converted greyscale picture MAY be written as RGB.
- HDR stills (PQ, HLG, gain maps): use the platform's SDR rendering of the picture (ignore the gain map); if the
  platform cannot, refuse with the reason (never output wrong colours silently).

### IR-8 Output formats per container (target of a conversion)

| Container | Cover art | Chapter pictures | Conversion target |
| --- | --- | --- | --- |
| MP4, M4A, M4B, M4V | `covr` item: JPEG, PNG or BMP | hidden picture track, JPEG (one format per track) | JPEG; a PNG cover within limits MAY be kept as PNG |
| MOV | `covr` written by the app's own writer (FFmpeg's MOV writer drops covers silently) | as MP4 | JPEG |
| MKV | attachment `cover.jpg` or `cover.png` (`cover_land`, `small_cover` for the variants), JPEG or PNG only | none (the only place, an attachment, is taken for cover art) | JPEG |
| WebM | none (no attachments) | none | not stored: listed as lost |
| MP3 | `APIC`, type 3, `image/jpeg` or `image/png` | `APIC` type 0 inside `CHAP`, ID3v2.3 | JPEG |
| FLAC | picture block, type 3, JPEG or PNG, block under 16 MiB | none | JPEG |
| Ogg (Vorbis, Opus, FLAC in Ogg) | `METADATA_BLOCK_PICTURE` comment (base64 of the FLAC picture block), JPEG or PNG; keep under **1 MB** | none | JPEG |

- A picture is stored byte for byte when the container holds its format and it is within the limits; otherwise it is
  converted once to the target.

### IR-9 JPEG output
- Baseline (not progressive), 4:2:0, quality **90**; if the result is over the role's byte limit (chapter **2 MB**,
  cover **8 MB**, Ogg cover **1 MB**), try 82, 74, 66, 58, then scale down by 0.8 at a time (at most six times), then
  refuse ("cannot be made small enough without becoming very small").
- No EXIF, XMP or IPTC in a converted picture; only the sRGB profile.

### IR-10 Transparency
- JPEG has none: flatten onto **black** after scaling (IR-5). A PNG kept byte for byte keeps its transparency.
- Say "Transparency filled with black" in the picture's details.

### IR-11 Black bars (letterbox, pillarbox)
- Detection on the already-scaled picture: from each edge, a row (or column) counts as bar when at least 98% of its
  pixels have every channel at most **24** of 255 and none above **40**; stop at the first row that is not bar.
- Offer removal only when bars are on **two opposite sides**, each at least **2%** of that dimension, the two within
  **2% or 4 px** of each other, and at least **50%** of the picture remains. Bars on all four sides (a "window box")
  MAY be offered as one crop.
- Never crop automatically. Show the picture before and after; crop only on the person's confirmation; then scale the
  cropped picture again to the limit if a full-size decode is cheap, else keep the cropped size.
- Known false positive: a dark scene with one bright area looks like bars (measured), which is why confirmation is
  required.

### IR-12 SVG
- Parse with an XML reader that refuses any `<!DOCTYPE>` with an internal subset, any entity declaration and any
  processing instruction other than the XML declaration.
- Keep only allowlisted elements and attributes: the shape, text, gradient, pattern, clip, mask, marker and simple
  filter elements of SVG 1.1 with their geometry and presentation attributes (the full list this version uses is in
  section 6.2 of this plan; any app MAY narrow it). Remove `script`, `foreignObject`, `iframe`, `embed`, `object`, `audio`, `video`, `canvas`,
  every `on*` attribute, `javascript:` anywhere, and SMIL or CSS animation (they do not affect a still result,
  section 6.4).
- References: `href` and `xlink:href` only to `#fragment` in the same document, or to `data:image/png` /
  `data:image/jpeg` whose decoded picture passes IR-4 with a limit of **20,000,000** pixels. Any other reference
  (http, https, file, relative path, other `data:` types) MUST make the app **refuse** the SVG, naming the reference,
  not silently drop it (a dropped reference changes how the picture looks). The one exception is the `href` of an
  `a` element (a link, which draws nothing): it is removed and the removal is listed.
- CSS (`<style>` and `style=`): refuse `@import`, `@font-face`, and `url()` other than `url(#fragment)`; remove
  `@keyframes`, `animation*` and `transition*`.
- Size: at most 5 MB, 10000 elements, 64 levels deep. The output size is the app's (IR-1), computed from `viewBox` or
  `width`/`height`; an SVG with neither is drawn at the role's limit, square.
- Render the cleaned copy with a renderer that fetches nothing (measured: macOS CoreSVG through AppKit `NSImage`;
  librsvg reads files beside the SVG, so it MUST only be given the cleaned copy in an empty folder), in a separate
  process with a time limit, onto a transparent canvas, then IR-10.

### IR-13 Telling the person
- Every refusal says what the picture is, which limit or rule it broke, what to do, and "Nothing was changed."
- Every conversion is shown with the picture (what was done and why) and logged.
- What a file loses (a cover the output cannot hold, a converted carried cover) is a listed detail approved before the
  job, with the value, the effect and the severity.

### IR-14 Metadata in pictures (subject to Q2)
- A JPEG kept byte for byte SHOULD lose its GPS block and camera serial number unless the person keeps them; nothing
  else in it changes.

---

## 5. Design for this app

### 5.1 ImagePrepare (new Swift helper, `src/image_prepare.swift` → `Contents/MacOS/ImagePrepare`)

Built by `BuildApp.command` like `AppleDecodeCheck` (target macOS 13.0, signed with the same identity, hardened
runtime). One JSON object on standard input, one on standard output, exit 0 on success, 2 with `{"error": "..."}` for
a plain refusal. Commands:

- `formats`: `{"read": ["public.png", ...], "svg": true|false, "macOS": "27.2.1"}` from
  `CGImageSourceCopyTypeIdentifiers()` and `NSImage.imageTypes`. The worker caches it per run.
- `inspect {path}`: header only (`CGImageSourceCreateWithURL` with `kCGImageSourceShouldCache: false`,
  `CGImageSourceCopyPropertiesAtIndex`): `type`, `frames`, `primary` (`kCGImagePropertyPrimaryImage`), `width`,
  `height` (after orientation), `orientation`, `hasAlpha`, `colorModel`, `profile`, `depth`, `exifLocation` (true when
  a GPS dictionary is present).
- `prepare {path, index, maxSide, background: "black", format: "jpeg", qualities: [90,82,74,66,58], maxBytes, crop?:
  {x,y,w,h}, detectBars: bool, out}`: decode-time downscale with
  `kCGImageSourceCreateThumbnailFromImageAlways`, `kCGImageSourceCreateThumbnailWithTransform`,
  `kCGImageSourceThumbnailMaxPixelSize = maxSide`; draw into an 8-bit sRGB `CGContext` filled with black; apply `crop`
  if given; write JPEG with `CGImageDestination` (`kCGImageDestinationLossyCompressionQuality`), no metadata, stepping
  quality and then scale as IR-9. Returns `{width, height, bytes, sha256, quality, steps: [...], bars?: {top, bottom,
  left, right}}`. `steps` are the plain lines of S10.
- `svg {path, maxSide, out}`: the path is the **cleaned** SVG (5.2); `NSImage(contentsOf:)`, size from the image,
  scaled to `maxSide`, drawn into a transparent sRGB bitmap, then the same flatten and JPEG as `prepare`.
- The worker runs it with an argument list, a 60-second timeout, `env -i` plus `HOME` and `TMPDIR`, and reads at most
  1 MB of its output. A crash or timeout is "This picture could not be read. Nothing was changed."

### 5.2 Worker side (`src/image_rules.py`, new; `src/svg_clean.py`, new)

- `image_rules.py` holds the IR constants (IR-1, IR-4, IR-9), `sniff(path)` (IR-2 by first bytes, reads at most 64
  KB), `check_header(facts, role)` (IR-4, plain refusals), `prepare(path, role, setting, crop=None)` which calls
  ImagePrepare, and the message texts of 5.5. No list of formats anywhere else.
- `svg_clean.py`: an expat reader with `EntityDeclHandler`, `StartDoctypeDeclHandler` and
  `ProcessingInstructionHandler` that refuse (the approach of `src/safe_xml.py`), an allowlist of elements and
  attributes (6.2), CSS checks with a small tokenizer (no CSS library), counting elements and depth, and checking each
  `data:` picture by decoding its base64 header bytes only and reading the size with the same header readers
  (PNG `IHDR`, JPEG SOF). Writes the cleaned SVG into a fresh empty scratch folder; returns the list of things removed
  (animation) or raises the refusal naming the first reference that reaches outside.

### 5.3 Where it plugs in

| Place | Change |
| --- | --- |
| `chapter_pictures.convert_image` | sniff, header check, then ImagePrepare `prepare` (or `svg_clean` + `svg`) with `maxSide = min(setting, 2160)`; JPEG within limits still kept byte for byte (D-127). `_sips_facts`, `_sips_jpeg` and the FFmpeg still path go. `SIDE_VIDEO` and `SIDE_SOUND` become one `CHAPTER_SIDE = 2160`; `MAX_SOURCE_SIDE` becomes 16384 plus the pixel limits. |
| `chapter_pictures.grab_frame` | unchanged except `GRAB_SIDE = min(1280, setting)`. |
| `chapter_pictures.store` (origin `kept`) | unchanged: kept pictures are copied, not decoded. |
| `ChapterPictures.swift` `chooseImage` and drag and drop | allowed types from IR-2 (`.png`, `.jpeg`, `.heic`, `.heif`, `UTType("public.avif")`, `UTType("public.jpeg-xl")`, `.webP`, `.svg`), minus any the `formats` reply says this Mac cannot read; TIFF removed. The worker still sniffs, because a file can be renamed. |
| Library package covers (`remux_helper` "Choose Artwork" for `poster`, `local_artwork`'s poster, `catalog_artwork`) | the picture that becomes the **embedded front cover** goes through `image_rules.prepare(role='cover')`; sidecar files are copied as today (S6). The dialog's hint changes from "JPEG or PNG" to the IR-2 list for the poster. |
| `library_metadata.packaged_items` | accepts only what `prepare` returned (JPEG or PNG within 5000). |
| `remux_helper.check_mux_compatibility` and the cover loop | a carried cover that MP4 or MOV cannot hold (not `mjpeg`, `png`, `bmp`) is converted with `prepare(role='cover')` instead of refusing the job, and predicted as a `cover-converted` loss item; to MKV, a cover not in JPEG or PNG is converted the same way and attached as `cover.jpg`. |
| `audio_export.command` | FLAC: map the first cover (FFmpeg writes the picture block); Ogg: write `METADATA_BLOCK_PICTURE` as a comment (measured), converted to JPEG at most 1 MB; the `cover art` left-out line stays only for WebM-like outputs. Converted covers are loss items. |
| `loss_items.py` | new kind `cover-converted` (cosmetic): "Cover picture converted from WebP (6000 × 4000) to JPEG (5000 × 3333), because MP4 files hold JPEG, PNG and BMP cover pictures." |
| Settings (app) | Settings, Pictures: two steppers (S2), "Offer to remove black bars" (S7), and the Q2 setting if (a). Sent to the worker as `MEEDYA_COVER_SIDE`, `MEEDYA_CHAPTER_SIDE`, like `MEEDYA_WEB_OPTIMISED`. |

### 5.4 Run-time format check

At the first picture of a run the worker asks ImagePrepare `formats`. If the sniffed format is not in `read` (or
`svg` is false for an SVG), the refusal names the format and the macOS that adds it (the known first versions from
1.2, written as "macOS 14 or later can read JPEG XL" only after IL0 confirms; until then "this Mac's macOS cannot
read JPEG XL pictures").

### 5.5 Messages (plain English, exact texts for the builder)

- Not accepted: "This picture is a GIF. The app accepts PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP pictures. Save it
  in one of those formats and choose it again. Nothing was changed."
- Too big: "This picture is 40000 by 30000 pixels. The largest the app reads is 16384 pixels on a side and 268 million
  pixels in all, so that reading it cannot run the Mac short of memory. Make a smaller copy and choose that. Nothing
  was changed." (WebP and JPEG XL: "... 150 million pixels in all for WebP pictures ...")
- File too large: "This picture file is 72 MB; the largest accepted is 50 MB. Nothing was changed."
- Not readable here: "This Mac's macOS cannot read JPEG XL pictures. Save it as PNG or JPEG and choose it again.
  Nothing was changed."
- Damaged or crashed: "This picture could not be read (it may be damaged). Nothing was changed."
- SVG reaching outside: "This SVG picture uses another file or a web address (http://example.com/logo.png). The app
  does not open those, because they could reveal files on this Mac or reach the internet. Save the SVG with the
  picture built in, or as PNG, and choose it again. Nothing was changed."
- SVG with scripts or entities: "This SVG picture contains a script (or: declares its own entities), which the app does
  not accept. Save it as PNG and choose it again. Nothing was changed." (Scripts are refused, not stripped, because a
  picture that relies on one would look different without it.)
- Details lines (S10): "Scaled down from 16000 × 16000 to 2160 × 2160 pixels (the largest chapter picture)."; "Converted
  from WebP to JPEG."; "Transparency filled with black."; "Turned as its camera said."; "This is a moving picture; only
  its first frame is used."; "This HEIC file holds 3 pictures; its main picture is used."; "Animation in this SVG is not
  kept; the picture shows its starting state."
- Black bars offer: "Black bars found above and below (140 pixels each). Remove Black Bars…" Sheet: before and after
  side by side, sizes under each, buttons "Remove Bars" and "Keep as It Is" (default).

---

## 6. SVG: how it is made safe, and the animation question

### 6.1 Approach

Refuse what reaches outside; remove what cannot affect a still picture; render the cleaned copy with a renderer that
fetches nothing, in a separate process. WebKit is not used: it is a full web engine (scripts, network), far more than a
still picture needs. librsvg is not part of macOS (Homebrew only; it reads files beside the SVG, 1.6), so it is not
bundled. QuickLook is not used (it is a service the app cannot limit). ImageIO cannot read SVG at all (1.2).

### 6.2 Allowlist (elements; attributes are the SVG 1.1 presentation and geometry attributes of each)

`svg`, `g`, `defs`, `symbol`, `use` (only `#fragment`), `title`, `desc`, `metadata` (dropped), `path`, `rect`,
`circle`, `ellipse`, `line`, `polyline`, `polygon`, `text`, `tspan`, `textPath` (only `#fragment`), `linearGradient`,
`radialGradient`, `stop`, `pattern`, `clipPath`, `mask`, `marker`, `filter` with `feBlend`, `feColorMatrix`,
`feComponentTransfer`, `feFuncR/G/B/A`, `feComposite`, `feFlood`, `feGaussianBlur` (stdDeviation at most 100),
`feMerge`, `feMergeNode`, `feOffset`, `feMorphology` (radius at most 100), `image` (only `data:image/png` or
`data:image/jpeg`), `style` (CSS checked). Anything else: refused if it can reach outside or run code (`script`,
`foreignObject`, `iframe`, `embed`, `object`, `feImage` with an outside `href`, `a` with `href` other than a fragment is
**kept but its `href` removed**, since a link does not draw), removed otherwise, and listed. `use` chains are limited to
depth 16 and 10000 drawn copies (the "billion laughs" of SVG: one `use` referencing a group of ten `use`, and so on).

### 6.3 What is checked

DOCTYPE with internal subset, entities, processing instructions: refuse. `on*` attributes and `javascript:`: refuse
(see 5.5). `href` and `xlink:href`: 6.2. CSS: `@import`, `@font-face`, `url(` other than `url(#...)`, `expression(`,
`behavior:`: refuse; `@keyframes`, `animation*`, `transition*`: remove. Fonts named in `font-family` are drawn with
system fonts (no font files are loaded). Sizes: 5 MB, 10000 elements, depth 64, `data:` pictures 20 million pixels
each and 20 MB of base64 in all.

### 6.4 Owner question: can the parts that only animate an SVG be kept when it is made safe?

The output is always a still picture (JPEG; a picture track or a tag holds stills only), so what matters is what the
**still** shows. Three kinds of SVG animation, separately:

- **SMIL animation** (`<animate>`, `<set>`, `<animateTransform>`, `<animateMotion>`, `<animateColor>`, `<mpath>`): this
  is not a script; it is declared in the markup, and it can be kept safely in an SVG that stays an SVG, with the same
  reference rules (its `href`, `values` and `from`/`to` may only point to `#fragment` or plain values; `<set>` on an
  `href` attribute must be refused, since it can swap in an outside address). In the **still** it changes nothing:
  both renderers draw the **starting state** (measured, 1.6: blue, not the red it animates to, even with
  `fill="freeze"`). Neither renderer can be asked to draw a later moment.
- **CSS animation** (`@keyframes`, `animation`, `transition`): also declarative, also safe to keep in an SVG that stays
  an SVG once `url()` and `@import` are checked; in the still, again only the **starting state** shows (measured).
- **Script-driven animation** (`<script>`, `requestAnimationFrame`, `setInterval`, event handlers): **not feasible to
  keep safely.** A script that "only animates" cannot be told apart from one that also does something else without
  running it, and any script can read the document, build addresses and fetch them. No checker can prove that a script
  only animates. It must be refused (or, in an app that only renders and never runs scripts, removed). In the still it
  makes no difference anyway: CoreSVG and librsvg never run scripts (measured: nothing fetched, nothing changed), so
  the still shows the picture as it is before any script runs.
- **So, for this app:** keeping any of the three would not change a single pixel of the result, and the parts kept
  would still have to be checked. The cleaner therefore **removes** SMIL and CSS animation (listed in the picture's
  details as "Animation in this SVG is not kept; the picture shows its starting state") and **refuses** scripts. An app
  that stores the SVG itself (for example a player or a web library showing artwork as SVG) MAY keep SMIL and CSS
  animation under IR-12's reference rules, and MUST still refuse scripts.

---

## 7. Work packages, in order

Rules of the run plan section 1 apply (tests, decision records, docs, commit and push "not yet reviewed", generated
fixtures only, no app launch). Tiers: gathering Sonnet medium; building Sonnet medium (Haiku medium where marked);
reviews and decisions Opus high.

| Package | What | Files | Tests | Acceptance | Tier |
| --- | --- | --- | --- | --- | --- |
| IL0 | Measurements still missing: a macOS 13 machine (ImageIO types, AVIF, JPEG XL, NSImage SVG, the eleven SVGs of 1.6 with a logging server); a large JPEG XL (needs a JPEG XL encoder in scratch, or the staged FFmpeg-complete build); HDR stills (PQ AVIF, HEIC gain map); Display P3 and 16-bit PNG; CMYK JPEG with a profile. Results appended to this plan as section 14 | this plan | none | each row measured or marked "not available" | Sonnet medium gathers; Opus high decides |
| IL1 | `image_rules.py` (sniff, header check, constants, messages), settings plumbing (`MEEDYA_COVER_SIDE`, `MEEDYA_CHAPTER_SIDE`), loss kind `cover-converted` | `src/image_rules.py`, `src/loss_items.py` | `tests/test_image_rules.py`: each of the 7 formats and 8 refused ones sniffed from generated bytes; renamed files; header limits at 16384/16385 and at the pixel limits; messages | all refusals plain, nothing decoded | Sonnet medium |
| IL2 | ImagePrepare helper and its build step | `src/image_prepare.swift`, `BuildApp.command`, a test that compiles it into scratch | `tests/test_image_prepare.py`: each format decoded; the 16000 × 16000 transparent PNG to 2160 with peak memory under 300 MB and to 5000 under 700 MB (measured by `/usr/bin/time -l`); EXIF 6 gives 900 × 1600; APNG, animated WebP and AVIF first frame; multi-picture HEIC primary; CMYK gives sRGB; timeout and crash give the plain message; `formats` lists the seven on this Mac | memory test fails on the old FFmpeg route (run once against it, recorded) | Sonnet medium |
| IL3 | SVG cleaner | `src/svg_clean.py` | `tests/test_svg_clean.py`: the eleven SVGs of 1.6 plus `use` bomb, `<set>` on `href`, `feImage` outside, `javascript:` in `href`, CSS `@import`, `@font-face`, nested `data:` SVG, 10001 elements, depth 65, a 21-million-pixel embedded PNG header; each refused or cleaned as 6.2 and 6.3 say; a logging server sees **no** request during render | no request reaches the server | Sonnet medium; **Opus review of this package alone** (security) |
| IL4 | Chapter pictures through the new path; 2160 limit; TIFF removed from the panel; formats from `formats` | `src/chapter_pictures.py`, `src/ChapterPictures.swift`, `src/chapter_files.py` | update `tests/test_chapter_pictures_*`; new cases: each format chosen, an SVG, a 16000 px PNG, an animated WebP; the existing 1920/3000 tests change to 2160 | the full suite passes; D-127 sizes replaced by D-129 | Sonnet medium |
| IL5 | Cover art: embedded front cover through `prepare(role='cover')`, 5000 limit, package dialogs' hint | `src/remux_helper.py` (package artwork), `src/library_metadata.py` (`packaged_items`) | `tests/test_cover_limits.py`: a 6000 × 4000 JPEG poster becomes 5000 × 3333 JPEG in `covr`, read back by Apple's reader; a 4000 px PNG within limits kept byte for byte; a WebP poster converted; a GIF refused; sidecar files byte for byte | Apple's reader returns the cover | Sonnet medium |
| IL6 | Carried covers the output cannot hold: convert with a `cover-converted` loss item (remux to MP4, MOV, MKV); FLAC and Ogg audio exports keep the cover | `src/remux_helper.py`, `src/audio_export.py` | MKV with `cover.webp` (as an image attachment) and a GIF cover remuxed to MP4 and MOV: converted, item predicted and approved, unapproved job stops (D-113); FLAC export keeps the cover (FFprobe); Ogg Opus export keeps it as `METADATA_BLOCK_PICTURE` (FFprobe reads an attached picture); covers already JPEG or PNG are byte for byte | no job refused that converts; nothing converted without an item | Sonnet medium |
| IL7 | App side: Settings, Pictures; Remove Black Bars sheet (before and after); details lines; Q2 setting if (a) | `src/ChapterPictures.swift`, `src/MacRemuxHelperApp.swift`, `src/LossNotice.swift` | type-check; window-less check of the bars offer rule (IR-11) on generated letterbox, pillarbox and dark-scene pictures (dark scene: offer is made only if two opposite bars; the sheet is never skipped) | never crops without the sheet | Sonnet medium |
| IL8 | Docs: USER_GUIDE "Pictures" topic (accepted formats, limits, conversions, SVG, black bars), help, PROJECT_PLAN section, decisions D-129 to D-133 and the README index, HANDOFF line | `docs/` | `check_decisions_recorded.py` | guide matches the messages | Haiku medium |
| R | Opus review of IL1 to IL8 (IL3 already reviewed) | | full suite | no serious finding left | Opus high |

Order: IL0 can run alongside IL1 (it only reads); IL2 before IL3 and IL4; IL4, IL5, IL6 in that order (each starts
from the previous commit); IL7 after IL4; IL8 last; then R.

---

## 8. Decisions to record (next free numbers, checked against `docs/decisions/README.md` just before writing: D-128 is the last)

- **D-129** Picture size limits and safety limits (S1, S2, S3; IR-1, IR-4): cover 5000, chapter 2160 (answer to Q1),
  settings that only lower them, header-first refusal at 50 MB, 16384 px a side, 268 million pixels (150 million for
  WebP and JPEG XL). **Supersedes D-127 in part** (its 1920 and 3000 sizes and its 16000 px refusal; the rest of D-127
  stands). Issue: IL-A.
- **D-130** Accepted picture formats, first frame of moving pictures, primary picture of several, everything else
  refused, the run-time format check (S5; IR-2, IR-3). Issue: IL-A.
- **D-131** One bounded reader for picture files (ImagePrepare, separate process, decode-time downscale), what is kept
  byte for byte and what is converted, carried covers converted with a `cover-converted` loss item, FLAC and Ogg exports
  keep covers, location in chosen JPEGs (answer to Q2) (S4, S6, S9, S10; IR-5 to IR-10, IR-14). Issue: IL-B.
- **D-132** SVG is cleaned by allowlist and rendered by CoreSVG in ImagePrepare; outside references and scripts
  refused; SMIL and CSS animation removed (S8; IR-12; section 6). Issue: IL-C.
- **D-133** Black bars are removed only on the person's confirmation after a before-and-after view (S7; IR-11).
  Issue: IL-B.

---

## 9. Tracker issue texts (for the lead to file; labels `enhancement` plus a status label)

**IL-A. Picture size limits and accepted picture formats (cover art 5000 px, chapter pictures 2160 px)**

A 16000 by 16000 transparent PNG used about 3.3 GB while being made into a chapter picture, because it was flattened
before it was scaled (measured again: 3151 MB; the code after `f301f38` still uses 1177 MB). This sets limits and makes
reading pictures cheap: cover art at most 5000 pixels on the longest side, chapter pictures at most 2160, both settings
that can only be lowered; pictures over 50 MB, over 16384 pixels a side or over 268 million pixels (150 million for WebP
and JPEG XL) refused before decoding. Accepted: PNG, JPEG, SVG, AVIF, HEIC, JPEG XL, WebP; moving pictures use their
first frame; everything else refused with the list. Plan: `docs/plans/image-limits-and-conversion.md` (packages IL1,
IL2, IL4, IL7). Decisions D-129, D-130. Acceptance: the 16000 px PNG becomes a 2160 px chapter picture with under 300 MB
peak memory; every refusal is a plain sentence.

**IL-B. Convert pictures an output cannot hold, and keep covers in FLAC and Ogg exports**

Today a remux to MP4 or MOV of a file whose cover is WebP or GIF is refused ("These tracks cannot be kept"), FLAC and Ogg
audio exports drop the cover, and FFmpeg's own MOV writer drops covers silently (the app writes them itself). After
this: a carried cover the output cannot hold is converted once to JPEG at most 5000 px, listed as a `cover-converted`
detail and approved before the job; FLAC keeps its picture block; Ogg keeps the cover as a `METADATA_BLOCK_PICTURE`
comment (measured readable). Black bars may be removed from a chosen picture only after a before-and-after view.
Packages IL5, IL6, IL7. Decisions D-131, D-133.

**IL-C. SVG pictures, made safe**

SVG pictures are accepted for covers and chapter pictures after cleaning: entity declarations, scripts, event handlers
and any reference to another file or web address make the app refuse the SVG with the reason; SMIL and CSS animation
are removed (a still shows the starting state anyway); the cleaned copy is drawn by macOS's own SVG renderer in a
separate helper process, which was measured to fetch nothing and read no other file. Package IL3, reviewed on its
own by Opus. Decision D-132.

**IL-D. Measure pictures on macOS 13 and the cases not yet measured**

Package IL0: ImageIO's readable types and NSImage SVG on macOS 13; a large JPEG XL's memory; HDR stills (PQ AVIF, HEIC
with a gain map); Display P3 and 16-bit PNG (with #277); a CMYK JPEG with a profile. Needs a macOS 13 machine (owner).

**IL-E (deferred, not built here). A front cover attachment for MKV library packages**

A poster chosen in the library package flow becomes the embedded cover of MP4 and MOV, but an MKV package only gets the
sidecar file. Matroska's convention is an attachment named `cover.jpg` or `cover.png`. Filed so it is not forgotten;
not part of the owner's request.

---

## 10. Human click-through list (owner, after IL7; nothing here was done by the planner)

1. H1 Chapter editor, Choose Image…: pick one picture of each format (PNG with transparency, JPEG from a phone held
   upright, HEIC from a phone, AVIF, JPEG XL, WebP, an SVG logo). Each appears, upright, with its details lines.
2. H2 Pick a GIF, a TIFF and a PDF: each is refused with the list of accepted formats, and nothing changes.
3. H3 Pick a very large picture (for example a 16000 px panorama): the app stays responsive; Activity Monitor shows
   ImagePrepare briefly under about 300 MB; the picture is 2160 on its longest side.
4. H4 Pick an animated WebP or APNG: "only its first frame is used".
5. H5 Pick an SVG that links to a web address: refused with the address named.
6. H6 Pick a film frame with black bars: the offer appears; the sheet shows before and after; Keep as It Is is the
   default; Remove Bars removes them. Pick a dark night scene: no crop without the sheet.
7. H7 Settings, Pictures: lower the chapter limit to 1280 and choose a picture: it is 1280. The steppers do not go
   above 5000 and 2160.
8. H8 Library package with a WebP poster: the MP4 shows the cover in the Finder and in the TV app; a remux of an MKV
   with a GIF cover to MP4 lists "Cover picture converted" before it starts.
9. H9 On a Mac with macOS 13 (if one is available): choose a JPEG XL and an SVG; either works, or the refusal names
   what this macOS cannot read.

---

## 11. Lines for HANDOFF, run plan and PROJECT_PLAN (when the lead files the issues)

- **HANDOFF** (one line under "Next"): "Picture limits and conversion (owner request 3 December 2026): plan
  `docs/plans/image-limits-and-conversion.md`, issues IL-A to IL-E, decisions D-129 to D-133 (to record when built),
  owner questions Q1 (2160 on the longest side, or a 3840 × 2160 frame) and Q2 (remove location from chosen JPEGs);
  packages IL0 to IL8 not started."
- **Run plan** (new entry): "Image limits and conversion (IL0 to IL8, R): plan
  `docs/plans/image-limits-and-conversion.md`. Measured 3 December 2026: the old flatten-then-scale route used 3151 MB
  on a 16000 px transparent PNG, today's route 1177 MB, ImageIO's decode-time downscale 132 MB (2160) and 515 MB (5000);
  ImageIO reads all seven formats on macOS 27 except SVG (AppKit's CoreSVG renders SVG and fetches nothing); FFmpeg
  9.0.2 has no JPEG XL decoder; `sips` crashes on animated AVIF; FFmpeg's MOV writer drops covers silently. Order IL0
  (parallel), IL1, IL2, IL3 (own Opus review), IL4, IL5, IL6, IL7, IL8, R."
- **PROJECT_PLAN** (new section "Picture limits and conversion"): "Cover art at most 5000 pixels and chapter pictures
  at most 2160 on the longest side; PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP accepted, everything else refused with
  the reason; pictures are read by a small helper that shrinks them while decoding (a 16000 px picture now needs about
  130 MB instead of 3 GB); pictures an output cannot hold are converted once and listed; SVG is cleaned and refused
  when it reaches outside itself; black bars removed only after a before-and-after view. Shared rules for the other
  MeedyaSuite apps: section 4 of the plan. Status: planned, not built."

---

## 12. What this plan does not change

D-126 (where chapter pictures live), D-128 (ID3v2.3), the JPEG-only rule for chapter pictures, the black background
of D-127, frame grabs (1280, exact frame, HDR rules), byte-for-byte copying of pictures already in files, and the
library sidecar files.

---

## 13. Generic texts for the affiliated repositories (for a later agent to post; nothing posted)

Exact names checked with `gh repo list` on 3 December 2026: public `MWBMPartners/MeedyaConverter`,
`MWBMPartners/MeedyaManager`, `MWBMPartners/MeedyaSuite-core`, `MWBMPartners/MeedyaDL`; private
`MeedyaSuite/MeedyaPlayer`, `MeedyaSuite/MeedyaSuite-specs`, `MWBMPartners/MeedyaDB`, `MWBMPartners/NetPLAYERapp`.
(`MWBMPartners/MeedyaSubtitler` also exists; it handles subtitles, and bitmap subtitles are not artwork, so nothing is
proposed for it.) The texts below name no person, path or private repository content. Where the specification is
cited, the canonical copy is proposed for `MeedyaSuite-core` (public), so that public repositories can link to it;
`MeedyaSuite-specs` points to it rather than holding a second copy (one source of truth).

**Shared project-plan entry (each repository adapts the last sentence):**

> **Image rules (artwork and chapter pictures).** Adopt the MeedyaSuite image rules, version 1.0: cover art at most
> 5000 pixels and chapter pictures at most 2160 pixels on the longest side, shape kept; still pictures in PNG, JPEG,
> SVG (cleaned), AVIF, HEIC, JPEG XL and WebP accepted, identified by content, and everything else refused with the
> reason; moving pictures use their first frame; size and pixel-count limits checked from the header before decoding;
> decoding shrinks the picture while reading it, so memory follows the output size (measured on macOS: about 130 MB
> instead of over 3 GB for a 16000 by 16000 transparent PNG); converted pictures are 8-bit sRGB baseline JPEG at
> quality 90 with transparency filled with black and no camera metadata; per-container targets (MP4 `covr`, Matroska
> `cover.jpg`/`cover.png`, ID3 `APIC`, FLAC picture block, Ogg `METADATA_BLOCK_PICTURE`); black bars removed only
> after the person confirms. In this repository it applies to: (see the issue).

**MWBMPartners/MeedyaSuite-core (public): issue "Publish the MeedyaSuite image rules and a shared implementation"**

> Publish the image rules (IR-1 to IR-14: size limits per role, accepted inputs and how to recognise them by their
> first bytes, moving pictures, header-first safety limits, memory bound by decode-time downscaling, orientation,
> colour, per-container output targets, JPEG output, transparency, black-bar detection with confirmation, SVG cleaning
> and rendering, messages, picture metadata) as a versioned document in this repository, so every MeedyaSuite app
> cites one copy. Provide, where the language allows, a small shared implementation: content sniffing, header readers
> (PNG, JPEG, WebP, ISO `ftyp` brands, JPEG XL signature), the limit checks and the message texts, with tests built
> from generated pictures. Platform decoders stay in each app (Apple ImageIO, libvips or similar elsewhere). Acceptance:
> the document is versioned; the sniffing and limit tests pass; each adopting repository links to it.

**MeedyaSuite/MeedyaSuite-specs (private): issue "Point to the image rules and record the cross-app decisions"**

> Add a pointer to the image rules in MeedyaSuite-core (not a copy), and record, for the suite, the decisions they
> rest on: the two size limits, the accepted inputs, first frame for moving pictures, refusal of SVGs that reach
> outside themselves, no automatic cropping. List which apps implement which roles (cover art, chapter pictures,
> library artwork, display) and the version of the rules each follows.

**MWBMPartners/MeedyaConverter (public): issue "Apply the image rules to artwork when converting"**

> When a file is converted, its cover art and chapter pictures travel with it. Apply the image rules: copy a picture
> byte for byte when the output container holds its format and it is within the limits; otherwise convert it once to
> the container's target (IR-8) at no more than 5000 pixels (cover) or 2160 (chapter), shape kept, and list the
> conversion to the person before the job. Covers that the output cannot hold at all (for example WebM) are listed as
> lost, never dropped silently. Pictures the person adds go through the same intake as everywhere else (accepted
> formats, header-first limits, decode-time downscale, SVG cleaning). Tests: generated files with covers in JPEG, PNG,
> BMP, WebP and GIF converted to MP4, MOV, MKV, MP3, FLAC and Ogg; peak memory for a 16000-pixel picture.

**MWBMPartners/MeedyaManager (public): issue "Library artwork within the image rules"**

> Library artwork (posters, backdrops, logos, embedded covers) is read for display and may be written back. Apply the
> image rules to everything the library reads or writes: header-first limits before decoding, decode-time downscaling
> to the size shown (thumbnails never decode the full picture), accepted formats with clear refusals, the 5000-pixel
> limit for embedded cover art written back to files, and SVG cleaning before any SVG artwork is drawn. Library
> sidecar files that are only copied need no decoding and keep their bytes.

**MWBMPartners/MeedyaDL (public): issue "Check downloaded artwork against the image rules"**

> Artwork downloaded with media (covers, thumbnails, chapter images) comes from outside and must be treated as
> untrusted. Before it is stored or embedded: identify the format from its content (not the server's MIME type or the
> address), check size and pixel count from the header, refuse formats outside the accepted list or convert them,
> shrink while decoding to the role's limit, and never fetch further addresses found inside an SVG. Embed covers in the
> container's target format (IR-8). Record what was converted in the download log.

**MeedyaSuite/MeedyaPlayer (private): issue "Display chapter art and covers within the image rules"**

> The player shows cover art and chapter pictures from files it did not make. Decode them with decode-time downscaling
> to the size on screen, check header limits first (a crafted file can claim enormous sizes), show the first frame of
> any moving picture, and render SVG artwork only after cleaning, with a renderer that fetches nothing. Show a chapter
> without its own picture as the file defines it (in MP4, Apple's players repeat the previous chapter's picture), and
> never let a damaged picture stop playback.

**MWBMPartners/MeedyaDB (private): issue "Artwork metadata fields for the image rules"**

> Store, for each artwork item: role (cover, chapter, poster, backdrop, logo), format as identified by content, width
> and height after orientation, byte size, content hash (SHA-256), whether it was converted and from what, whether it
> was cropped, colour space of the source, and the version of the image rules applied. These let the apps avoid
> decoding a picture only to learn its size, and let a later rules version find artwork that needs another pass.

**MWBMPartners/NetPLAYERapp (private): issue "Artwork in NetPLAYER within the image rules"**

> Wherever NetPLAYER shows or stores artwork (covers, channel or programme images, chapter pictures), apply the image
> rules: content sniffing, header-first limits, decode-time downscaling to the display size, first frame of moving
> pictures, SVG only after cleaning with a renderer that fetches nothing, and clear refusals. Artwork fetched from the
> network is untrusted and is checked before it is decoded.

---

## 14. Build record (3 December 2026, builder: Sonnet, not yet reviewed)

Packages IL1 to IL8 are built on `feature/audio-formats` (commits in `git log`, messages start with the package name). Decisions D-129 to D-133. Issues: IL-A #280, IL-B #281, IL-C #282, IL-D #283, IL-E #284, new IL-F #285 (palette PNG), the human click-through #286.

**Owner decisions of 3 December 2026 (settled, not asked again):** longest side 5000 (cover) and 2160 (chapter), shape kept, read literally (Q1 = a); settings can only be lowered; accepted inputs exactly PNG, JPEG, SVG (sanitised), AVIF, HEIC, JPEG XL, WebP; convert inside the app to a format the output holds at the supported maximum size; black-bar cropping offered with before and after, never automatic; location and camera serial number in a picture the person chooses are removed by default with a setting to keep them (Q2 = a, applied from the privacy principle).

**Applied from the owner's principles, not asked (listed so they can be checked):**
- Q2 (location) as above, and a converted picture carries no camera details at all, whatever the setting.
- MKV output keeps carried covers exactly as they are (the plan's table said convert for MKV too): MKV never refused them, and converting would change files that worked ("change nothing when unsure"). Only MP4 and MOV convert. A WebP image attached in an MKV (FFmpeg does not report it as a cover) is taken as a cover for MP4 and MOV.
- PNG with a palette or interlacing is opened whole by Apple's reader (measured below), so it has its own limit of 64 million pixels, with a message that says what to do. Streaming it would lift this (#285).
- An SVG smaller than 1024 pixels is drawn at 1024 on its longest side (a drawing has no pixels of its own and loses nothing), at most the role's limit.
- FLAC keeps a JPEG or PNG cover as it is up to 8 MB; OGG up to 1 MB (a larger one is converted smaller and listed); the OGG comment goes through a metadata file because a megabyte does not fit on a command line (measured: `Argument list too long`).
- A poster chosen in the package dialog may be any accepted format; a JPEG or PNG poster is kept (the sidecar file is copied byte for byte), other formats become a JPEG poster.

**IL0 (measurements still missing):** done here: peak memory of the helper by `/usr/bin/time -l`, 16000 x 16000 transparent PNG: **141 MB to 2160, 499 MB to 5000, 1250 MB for the old FFmpeg route** (the plan's 132, 515 and 1177 MB were close; the test bounds are 300 and 700 MB). New finding: the same size as a palette PNG (1-bit or 8-bit colormap) or an interlaced RGBA PNG takes **1.07 GB** (opened whole); grey 8-bit 43 MB, grey 1-bit 278 MB, RGB 133 MB, RGBA 141 MB. FFmpeg classes a GIF cover as a picture track but a WebP attachment as a plain attachment (measured). Not available here, so not measured: macOS 13 (ImageIO types, AVIF, JPEG XL, NSImage SVG), a large JPEG XL (no encoder; a staged generated sample is used for the format test only), HDR stills, Display P3 and 16-bit PNG, CMYK with a profile. They stay in #283; the helper asks the running macOS which formats it reads.

**Tests (focused, all passing at the time of each commit):** `tests/test_image_rules.py`, `test_image_prepare.py` (memory, EXIF turn 900 x 1600, moving pictures, HEIC main picture, CMYK, crash and hang messages, build script), `test_svg_clean.py` (a logging server sees no request), `test_chapter_picture_formats.py`, `test_cover_limits.py` (Apple's reader reads the cover), `test_cover_conversion.py`, `test_picture_bars.py`; the older `test_chapter_pictures_*` were updated from 1920 and 3000 to 2160. The windows were not opened (human list #286); the Swift was type-checked with the BuildApp source list.

