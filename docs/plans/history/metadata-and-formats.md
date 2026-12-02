# Keeping every flag and item of metadata, and full TS/M2TS/MPEG support: research and plan

Status, 1 December 2026: research for #70 and #71 (D-043 to D-046). Not built and not independently checked. Test scripts it mentions were temporary.

For: MacRemuxHelper (MeedyaMuxer), decisions D-032, D-033, D-043, D-044, D-045, D-046; issues #70 and #71.
Date: 1 December 2026. Worktree read: `MacRemuxHelper-apac`, branch `feature/audio-formats`, HEAD `2223594`.
Nothing in the repository was edited, committed or pushed. (The worktree already had an uncommitted change to
`docs/plans/exact-starts.md` before this work; it was left alone. Importing the worker for the tests will have
refreshed the git-ignored `src/__pycache__` bytecode.)

Tools on this Mac used for the tests: FFmpeg/FFprobe 9.0.2, MKVToolNix 103.0, GPAC MP4Box 26.07, MediaInfo 26.10,
ExifTool 13.55, dovi_tool and hdr10plus_tool. TSDuck and a teletext decoder (libzvbi) are not installed.

**How the tests were run.** Every test file was generated here with FFmpeg or MKVToolNix (no user media). The app's
own worker functions (`copy_plain`, `run_native_job`, `run_join_job`, `run_metadata_job`) were called directly from a
small harness with every dialog replaced by an error, the run log redirected into the scratch folder, and the app
never launched. All scripts and outputs are in this folder: `gen.sh`, `gen2.sh`, `gen3.sh` (test files), `harness.py`
(calls the worker), `dbg_remux.py`, `inventory.py` (lists flags and metadata of a file, or the differences between
two), `ts_breaks.py` (finds where a transport stream was spliced), `gen/` (inputs), `out/` (results), `logs/`.

**Source marks used below.** [Std] a published standard; [Doc] a tool's own documentation or source code;
[Test] measured here on a generated file; [Code] read in the app's source. Where something was not tested it says
so.

---

## Summary: what matters most

1. **In-picture signals survive; container declarations can hide them.** Anything carried inside the compressed
   video or audio (aspect ratio in the sequence header or SPS, AFD, bar data, closed captions, timecode SEI, HDR SEI,
   field and telecine flags, AC-3 dialogue level and mix data) is kept by every copy path, because the app copies the
   bytes unchanged. [Test: a marker SEI survived remux to MKV and MOV, join and trimmed join.] The losses come from
   the *container* around them:
   - **Aspect ratio switches are hidden.** A transport stream that switches from 4:3 to 16:9 part-way through
     (as broadcasts do around adverts) is "saved and verified" by the plain copy into MKV, MP4 and MOV, but each
     output declares the first shape for the whole file, so FFmpeg-based players show all 200 frames as 4:3 where the
     source has 100 at 4:3 and 100 at 16:9. [Test, `out/cont/`] MP4/MOV can be fixed (below); MKV cannot hold a
     change at container level.
   - **The plain-copy check cannot see a lost SEI or parameter set.** It hashes video after removing SEI, SPS, PPS
     and AUD units (`plain_copy.COMMON_FORM`), so dropped AFD, captions, HDR10+ or a dropped aspect change would
     pass. [Code] A separate SEI-only and parameter-set-only digest closes this gap. [Test: `filter_units=pass_types=6`
     and `pass_types=7|8` digests match between the MKV source and the MOV remux.]
2. **The TS splice failure is not damage.** The packet FFmpeg calls corrupt is byte-identical to the original; the
   real problems are a continuity-counter break and a timestamp restart at the join. Splitting the file at the exact
   byte where the second recording begins gives two files identical to the original recordings, which the existing
   Joining code then joins and verifies. [Test]
3. **The MPG to MP4/MOV failure is one wrong audio timestamp** given by FFmpeg's reading of the program stream (one
   AC-3 frame gets the next frame's time). A guarded one-packet-lookahead repair with FFmpeg's `setts` filter gives a
   perfect frame cadence, identical audio bytes, and a valid MP4. [Test]
4. Testing the other paths found **22 further faults**, several serious (section B.9): a MOV or MP4 with a timecode
   track cannot be remuxed to any output; an MKV with cover art cannot be remuxed to MKV; regional language codes such
   as en-GB are dropped silently by remux; AAC start padding moves by 16 samples going MKV to MP4; HDR10 metadata held
   only inside the HEVC stream is not recognised or written to the container; a TS with a programme-table change
   is "verified" with every track duplicated.
5. Write-back has been **proven** for: regional languages (MKV and MP4/MOV), segment title, HDR10 container metadata
   (MKV then MP4 `mdcv`/`clli`/`colr`), exact AAC start padding (MP4 edit list), Blu-ray PCM (lossless to standard
   PCM, identical samples), PS audio timing, and the TS splice. Exact commands are in B.8 and C.

One question for the owner remains (section E.3). Everything else is settled by D-032, D-043, D-044, D-046 and the
owner's standing principles, and is listed in E.2.

---

## A. Inventory of flags, metadata and signals

Columns: **Where** = where it lives; **Copy** = whether a byte copy keeps it automatically; **Source**.
"In-stream" means inside the compressed video or audio, so any byte-exact copy keeps it; "container" means the
wrapper, so it must be carried or written back.

### A.1 Signals inside the video stream (all containers)

| Item | Where | Copy | Notes and source |
| --- | --- | --- | --- |
| Aspect ratio (SAR/DAR) and its changes | MPEG-2 sequence header `aspect_ratio_information` and sequence display extension; H.264/HEVC SPS VUI `aspect_ratio_idc`/`sar_*`; a change is a new sequence header or SPS | yes, but a container value overrides it in most players | ITU-T H.262 6.3.3; H.264/H.265 Annex E [Std]. FFmpeg `av_guess_sample_aspect_ratio` prefers the container value [Doc]; shown in `out/cont/` [Test] |
| Pan-scan | MPEG-2 picture display extension; H.264 pan-scan rectangle SEI | yes | H.262 6.3.12; H.264 D.2.4 [Std] |
| AFD (Active Format Description) | MPEG-2 user data `DTG1`; H.264/HEVC SEI registered T.35 | yes | SMPTE ST 2016-1, ETSI TS 101 154 Annex B, ATSC A/53 Part 4 [Std]. FFmpeg exposes it as frame side data [Doc] |
| Bar data | MPEG-2 user data `GA94` type 0x06; SEI T.35 | yes | ATSC A/53 Part 4, SMPTE ST 2016-1 [Std] |
| Closed captions CEA-608/708 | MPEG-2 user data `GA94` type 0x03; H.264/HEVC SEI | yes (the app also extracts them for MP4/MOV) | CTA-608-E, CTA-708-E, ATSC A/53 [Std] |
| Interlacing, field order | MPEG-2 `progressive_sequence`, `top_field_first`, `picture_structure`; H.264 `frame_mbs_only`, field pictures, `pic_struct` SEI | yes | H.262 6.3.10; H.264 D.2.3 [Std]. MKV `FieldOrder`, MOV `fiel` also declare it (A.2, A.3) |
| Soft telecine (3:2 pulldown) | MPEG-2 `repeat_first_field` with `top_field_first` per picture; H.264 `pic_struct` | yes; but container frame timing must follow the field repeats | H.262 6.3.10 [Std]. Not tested (FFmpeg's encoder cannot set it) |
| Colour description and range | MPEG-2 sequence display extension; H.264/HEVC VUI `colour_primaries`, `transfer_characteristics`, `matrix_coefficients`, `video_full_range_flag` | yes | ITU-T H.273 [Std] |
| Chroma sample location | H.264/HEVC VUI `chroma_sample_loc_type` | yes | H.264 E.2.1 [Std]; MKV `ChromaSitingHorz/Vert` also declares it |
| HDR10 static metadata | HEVC SEI mastering display colour volume and content light level | yes | SMPTE ST 2086, CTA-861.3 [Std]. Container copies are separate (A.2, A.3) |
| HDR10+ dynamic metadata | HEVC SEI T.35 ST 2094-40 | yes (the HDR path removes it only when asked) | SMPTE ST 2094-40 [Std]; `hdr_metadata.remove_hdr10plus` [Code] |
| Dolby Vision RPU and enhancement layer | HEVC NAL types 62 and 63 | yes | Dolby Vision bitstream spec [Doc] |
| HLG compatibility | HEVC SEI alternative transfer characteristics | yes | H.265 D.2.37 [Std] |
| 3D frame packing; multiview | H.264/HEVC frame packing SEI; MVC / MV-HEVC layers | yes | H.264 D.2.26, H.265 Annex G [Std] |
| Display orientation | H.264/HEVC display orientation SEI | yes | H.264 D.2.27 [Std]; container matrix is D-043 |
| Timecode | MPEG-2 GOP header `time_code`; H.264/HEVC picture timing / time code SEI | yes | H.262 6.3.8; H.264 D.2.3 [Std] |
| Camcorder recording data (AVCHD "MDPM": date, camera, exposure, GPS) | H.264 SEI user data unregistered | yes, but the date is not copied to a container date | ExifTool H264 tag documentation [Doc]. Write-back: read with `exiftool -H264:all`, write as `creation_time` |
| Film grain parameters | AV1 sequence/frame header; H.264/HEVC film grain SEI | yes | AV1 spec 6.8.20; H.264 D.2.21 [Std] |
| Declared bit rate / VBV | MPEG-2 sequence header; H.264 HRD | yes | the app already ignores the declared MPEG-2 maximum when joining (D-001) [Code] |

### A.2 Signals inside the audio stream

| Item | Where | Copy | Source |
| --- | --- | --- | --- |
| AC-3/E-AC-3 dialogue level, compression (`compr`, `dynrng`), downmix levels and mode, Dolby Surround EX, room type, mixing level, copyright and original bits | AC-3/E-AC-3 bitstream information | yes | ETSI TS 102 366 [Std]; the app reads these (#53, D-006) [Code] |
| AC-3 service type (`bsmod`: complete main, visually impaired, hearing impaired, commentary, dialogue, emergency, voice-over, karaoke) | AC-3 header | yes; FFmpeg shows it as "Audio Service Type" side data | TS 102 366 [Std]; `significant_side_data` [Code] |
| Dolby Atmos (E-AC-3 JOC, TrueHD), DTS:X, Auro-3D | extension substreams / low bits | yes | TS 102 366 Annex H; DTS ETSI TS 102 114 [Std]; D-012 |
| AAC program config element, MPEG-D DRC loudness | AAC bitstream / `ludt` box | yes in-stream; `ludt` is container | ISO/IEC 14496-3, ISO/IEC 23003-4 [Std] |
| Opus output gain, channel mapping, pre-skip | Opus identification header (codec private) | yes | RFC 7845 [Std] |
| AC-4 presentations, dialogue enhancement | AC-4 TOC | yes | ETSI TS 103 190 [Std] |

### A.3 MP4, MOV, M4V, M4A (ISO base media and QuickTime)

| Item | Box | Source |
| --- | --- | --- |
| Pixel aspect override | `pasp` in the sample entry; **when absent, the codec's own value applies, including changes** | ISO/IEC 14496-12 12.1.4 [Std]; [Test] removing it brought back the switch |
| Aspect changes, decoder setup changes | several sample entries in `stsd`, chosen per chunk by `stsc` `sample_description_index`; or in-band parameter sets with `avc3`/`hev1` | ISO/IEC 14496-12 8.5.2, 8.7.4; ISO/IEC 14496-15 [Std]; [Test] GPAC made two MPEG-2 entries, 16:15 and 64:45 |
| Clean aperture (crop); production and encoded sizes | `clap`; QuickTime `tapt` (`clef`, `prof`, `enof`) | 14496-12 12.1.4; QuickTime File Format [Std]. FFmpeg writes `clap` from MKV crop [Test] |
| Display size, rotation and mirroring | `tkhd` width/height and matrix | 14496-12 8.3.2 [Std]; D-043 |
| Field order | `fiel` (QuickTime) | QuickTime File Format [Std]. FFmpeg did not write `fiel` for interlaced H.264 in MOV [Test] |
| Colour | `colr` (`nclx`, QuickTime `nclc`, ICC profile); `gama` | 14496-12 12.1.5; QuickTime [Std] |
| HDR container metadata | `mdcv`, `clli`, Dolby Vision `dvcC`/`dvvC` | 14496-12 (2022 edition) [Std]; Dolby Vision in ISOBMFF [Doc] |
| 3D, spherical, Apple spatial | `st3d`, `sv3d`, `vexu`, `hfov`, track references `vdep` | Google Spatial Media spec; Apple HEVC stereo video [Doc]; `video_preservation.py` [Code] |
| Track enabled, in movie, alternate group, volume, layer | `tkhd` | 14496-12 8.3.2 [Std] |
| Language; regional language | `mdhd` (3 letters); `elng` (BCP 47, e.g. en-GB) | 14496-12 8.4.2, 8.4.6 [Std] |
| Track roles | QuickTime `udta` `tagc` characteristics (`public.accessibility.describes-video`, `.transcribes-spoken-dialog`, `.describes-music-and-sound`, `public.main-program-content`, `public.auxiliary-content`, `public.easy-to-read`, `public.translation`, `public.subtitles.forced-only`); MPEG/DASH `kind` boxes | Apple AVFoundation media characteristics; 14496-12 8.10.4 [Doc/Std]. The app maps these (`library_metadata`) [Code] |
| Track name | QuickTime `udta` `name`; handler name | QuickTime [Std] |
| Start delay, trimming, encoder priming | `elst` edit list; `sgpd`/`sbgp` `roll` (AAC); iTunes `iTunSMPB` | 14496-12 8.6.6, 10.1; Apple TN "AAC encoder delay" [Std/Doc] |
| Audio channel layout | QuickTime `chan`; ISO `chnl` | QuickTime; 14496-12 12.2.4 [Std] |
| Loudness | `ludt` (`tlou`, `alou`) | 14496-12 12.2.7 [Std] |
| Timecode | `tmcd` track referenced by `tref` `tmcd` | QuickTime File Format [Std] |
| Chapters | QuickTime text track via `tref` `chap`; Nero `chpl` | QuickTime; Nero spec [Doc] |
| Recording details | `udta` (`©xyz`, `©mak`, `©mod`, `©day`), `meta` with `keys`/`ilst` (`com.apple.quicktime.*`), 3GPP `loci`, XMP `uuid` | QuickTime metadata [Doc]; D-032 [Code] |
| Timed metadata | `mebx` tracks | Apple [Doc]; D-032 copies these whole |
| Library tags | `ilst` iTunes atoms, cover `covr` | Apple iTunes metadata [Doc] |
| Creation and modification times | `mvhd`, `tkhd`, `mdhd` | 14496-12 [Std] |
| Attachments (fonts, files) | no standard; ISO items (`meta` with `iinf`/`iloc`) can hold a file | 14496-12 8.11 [Std]. Not tested |

### A.4 MKV, MKA, MK3D, WebM (Matroska)

| Item | Element | Source |
| --- | --- | --- |
| Display size and unit | `DisplayWidth`, `DisplayHeight`, `DisplayUnit` (pixels, cm, inches, aspect ratio); **one value per track; absent means square pixels** | RFC 9559 5.1.4.1.28 [Std]; [Test] deleting them made FFmpeg report 1:1 |
| Crop | `PixelCropTop/Bottom/Left/Right` | RFC 9559 [Std] |
| Interlacing, field order | `FlagInterlaced`, `FieldOrder` | RFC 9559 [Std]; FFmpeg writes them [Test] |
| Colour, chroma siting, range, HDR | `Colour` (`MatrixCoefficients`, `TransferCharacteristics`, `Primaries`, `Range`, `ChromaSitingHorz/Vert`, `MaxCLL`, `MaxFALL`, `MasteringMetadata`) | RFC 9559 [Std] |
| Dolby Vision configuration | `BlockAdditionMapping` with `dvcC`/`dvvC` | Matroska codec mappings; Dolby [Doc] |
| 3D and projection | `StereoMode`, `AlphaMode`, `Projection` (type, private, yaw, pitch, roll) | RFC 9559 [Std]; D-043, `video_preservation.py` [Code] |
| Track flags | `FlagEnabled`, `FlagDefault`, `FlagForced`, `FlagHearingImpaired`, `FlagVisualImpaired`, `FlagTextDescriptions`, `FlagOriginal`, `FlagCommentary` | RFC 9559 [Std] |
| Language | `Language` (3 letters, legacy) and `LanguageIETF` (BCP 47) | RFC 9559 [Std] |
| Track name, UID, number | `Name`, `TrackUID` | RFC 9559 [Std] |
| Start padding and seek pre-roll | `CodecDelay`, `SeekPreRoll`, `DiscardPadding` in blocks | RFC 9559 [Std] |
| Track delay | first block timestamp (mkvmerge `--sync`) | MKVToolNix [Doc] |
| Header compression | `ContentEncoding` (header stripping) | RFC 9559 [Std] |
| Attachments | `AttachedFile` (name, MIME type, description, UID) | RFC 9559 [Std] |
| Tags | `Tags` with targets (50 = film/episode, 30 = track/chapter...) | Matroska tagging spec [Std] |
| Chapters | editions, ordered, hidden, nested, `ChapLanguageIETF`, `ChapterSegmentUID` | RFC 9559 [Std]; D-010, D-013 |
| Segment title, date, linking | `Title`, `DateUTC`, `SegmentUID`, `PrevUID`/`NextUID` | RFC 9559 [Std] |
| Aspect changes | **no element**; only the stream can carry them | RFC 9559 (no per-block aspect) [Std] |
| Timecode | **no standard element**; FFmpeg and MKVToolNix use a `TIMECODE` tag | FFmpeg [Doc/Test: MXF to MKV wrote `TIMECODE=00:00:00:00`] |
| Teletext, SCTE-35, ID3, KLV data tracks | **no codec ID**; FFmpeg refuses data tracks in Matroska | [Test: "Only audio, video, and subtitles are supported for Matroska"] |

WebM is the same with fewer codecs and no attachments, chapters editions or most flags in common players.

### A.5 MPEG-TS, M2TS, MTS (transport streams, broadcast and Blu-ray)

| Item | Where | Source |
| --- | --- | --- |
| Programmes (channels) and their streams | PAT, PMT; `program_number` | ISO/IEC 13818-1 2.4.4 [Std] |
| Programme table changes | PMT `version_number`, changed PIDs | 13818-1 [Std]; FFmpeg `-merge_pmt_versions` [Doc] |
| Stream type and identity | PMT `stream_type`; registration descriptor (`AC-3`, `HDMV`, `BSSD` for SMPTE 302M, `Opus`, `KLVA`, `ID3 `); stream identifier (`component_tag`) | 13818-1 2.6.8; ETSI EN 300 468 [Std] |
| Language and audio role | ISO 639 language descriptor with `audio_type` (1 clean effects, 2 hearing impaired, 3 visual impaired commentary) | 13818-1 2.6.18 [Std]; FFmpeg maps to dispositions [Test: visual impaired kept] |
| Audio description, receiver mix | DVB supplementary audio descriptor (mix type, editorial classification, language) | EN 300 468 6.4.10 [Std] |
| Component (aspect, HD, audio mode, AD) | DVB component descriptor in EIT/SDT (`stream_content`, `component_type`) | EN 300 468 6.2.8 [Std] |
| AC-3/E-AC-3/AAC/DTS descriptors | descriptor tags 0x6A, 0x7A, 0x7C, 0x7B | EN 300 468 Annex D [Std] |
| Channel name and provider | SDT service descriptor | EN 300 468 6.2.33 [Std]; FFmpeg `service_name`/`service_provider` [Test] |
| EPG: event name, description, genre, parental rating, start, duration | EIT present/following and schedule (short, extended, content, parental rating descriptors); ATSC PSIP EIT/ETT | EN 300 468 5.2.4; ATSC A/65 [Std]. FFmpeg and MKVToolNix do not carry it [Doc] |
| Broadcast date and time | TDT/TOT | EN 300 468 5.2.5 [Std] |
| ATSC channel names | VCT | ATSC A/65 [Std] |
| DVB subtitles | stream type 0x06 + subtitling descriptor (language, `subtitling_type` incl. hard of hearing and aspect, page ids) | ETSI EN 300 743, EN 300 468 6.2.41 [Std] |
| Teletext and teletext subtitles | teletext descriptor (language, type, magazine, page) | ETSI EN 300 706, EN 300 472 [Std] |
| Ad and splice markers | SCTE-35 | ANSI/SCTE 35 [Std] |
| Timed ID3, KLV | PES with registration | 13818-1 Amd; SMPTE RP 217 [Std] |
| Clock and timing | PCR, 33-bit PTS/DTS (wraps every 26.5 hours), `discontinuity_indicator`, `continuity_counter` | 13818-1 2.4.3 [Std] |
| PES timing rule | a PES PTS belongs to the first access unit that *starts* in that PES | 13818-1 2.4.3.7 [Std] |
| Blu-ray M2TS | 192-byte packets with arrival time stamp; LPCM (`pcm_bluray`), PGS (0x90), interactive graphics (0x91), text subtitles (0x92), TrueHD with AC-3 core on one PID, secondary audio and video | Blu-ray BD-ROM Part 3 [Std, licensed]; FFmpeg and MKVToolNix docs [Doc] |
| Blu-ray languages, chapters, angles | **not in the .m2ts**: in `CLIPINF/*.clpi` and `PLAYLIST/*.mpls` (STN table, PlayListMarks) | BD-ROM Part 3 [Std]; MKVToolNix reads `.mpls` [Doc: `mkvmerge --list-types`] |
| AVCHD camcorder data | MDPM in H.264 SEI (date, camera, GPS) | ExifTool docs [Doc] |

### A.6 MPEG-PS, VOB, MPG, EVO, MOD/TOD, VRO (program streams)

| Item | Where | Source |
| --- | --- | --- |
| Streams and types | PES stream ids; private stream 1 sub-ids (AC-3 0x80, DTS 0x88, LPCM 0xA0, subpictures 0x20); optional program stream map | ISO/IEC 13818-1 2.5 [Std] |
| Languages, aspect/display mode, chapters, subpicture colour palette | **not in the VOB**: in the DVD `IFO` files | DVD-Video spec [Std, licensed]. Without the IFO, DVD subtitles lose their colours and every track loses its language [Doc] |
| Recording data (MOD/TOD camcorders) | `.MOI` sidecar (date, aspect) | camcorder formats [Doc] |
| Nothing else at container level | MPEG-1 system streams carry no language or role at all | [Test: `prog.mpg` has no languages] |

### A.7 Other inputs the app accepts or could accept

| Container | Notable items | Source |
| --- | --- | --- |
| AVI / DivX | `strf` BITMAPINFOHEADER/WAVEFORMATEXTENSIBLE (channel mask), `vprp` (aspect, field info), INFO tags, `IDIT` date, OpenDML | Microsoft AVI/OpenDML [Doc] |
| ASF / WMV / WMA | content description, extended content (WM/ tags), language list, aspect ratio, DRM | ASF spec [Doc] |
| MXF | descriptors: aspect, AFD, frame layout, field dominance, colour siting, sampled/display rectangles (crop), UMIDs, timecode track, descriptive metadata, audio channel labels (MCA) | SMPTE ST 377-1, ST 377-4 [Std]; [Test] FFmpeg exposes UMIDs, company, timecode |
| Ogg / OGV / OGA / Opus | Vorbis comments, Skeleton roles/languages, Opus gain and pre-skip | RFC 7845, Xiph Skeleton [Std] |
| FLV / F4V | onMetaData | Adobe [Doc] |
| WTV | Media Center title, description, broadcast date, channel | Microsoft [Doc] |
| DV | DIF subcode: date and time recorded, timecode, aspect (16:9 flag) | IEC 61834 [Std] |
| Raw H.264/HEVC/MPEG-2 | only in-stream signals; no times | [Code] the app times them with mkvmerge |
| Audio files | ID3v2 (incl. pictures, chapters `CHAP`), APE tags, Vorbis comments, WAV `LIST`/`bext` (BWF), CAF `info` and channel layout, AIFF chunks | various [Doc]; #62 |

---

## B. What each processing path keeps today, and how losses can be written back

### B.1 Test files

| File | What it is |
| --- | --- |
| `gen/a43.ts`, `gen/b169.ts` | MPEG-2 interlaced (top field first) 720×576, 4 s, 4:3 and 16:9; two AC-3 tracks, the second flagged audio description; channel name and provider |
| `gen/splice.ts` | the two recordings above joined end to end (as a recorder or `cat` would) |
| `gen/hsplice.ts` | the same with H.264 (SAR 16:15 then 64:45) |
| `gen/continuous.ts` | one continuous stream whose sequence header switches 4:3 to 16:9 at 4 s (broadcast style, no splice) |
| `gen/prog.mpg`, `gen/prog.vob`, `gen/fmt/clip.evo` | program streams with MPEG-2 and two AC-3 tracks |
| `gen/disc.m2ts` | 192-byte M2TS, H.264, Blu-ray LPCM, 5.1 AC-3 |
| `gen/wrap.ts` | H.264 crossing the 33-bit timestamp wrap |
| `gen/multi.ts` | two programmes ("One", "Two") |
| `gen/pmtchange.ts` | a recording whose programme table changes version and PIDs mid-file |
| `gen/damaged.ts` | three packets removed and two damaged |
| `gen/rich.mkv` and variants | H.264 interlaced with full colour, chroma location top-left, crop, a marker SEI; AAC (original, default), Opus (commentary, pt-BR, 200 ms delay), AC-3 5.1 (visual impaired); forced + hearing-impaired SRT; regional languages; global tags; chapters with languages; a text attachment and cover art |
| `gen/rich.mov` | MPEG-2 16:9, PCM 24-bit and AAC, chapters, timecode track, title, comment, date, place, maker and model |
| `gen/hdr.mkv` | HEVC 10-bit PQ with HDR10 metadata inside the stream only |

### B.2 Plain copy (TS, M2TS, MPG, VOB and other non-native inputs)

| Input | MKV | MP4 | MOV |
| --- | --- | --- | --- |
| a43.ts (clean TS) | OK: field order, aspect, languages, AD flag, channel name kept; no default flag added | OK; default flag added to first video and audio; channel name kept | OK; AD flag restored by the app's characteristics tag |
| splice.ts, hsplice.ts | **fails**: "corrupt input packet" | **fails** | **fails** |
| continuous.ts (aspect switch) | "verified", but **switch hidden** (all frames 4:3) | same | same |
| damaged.ts | **fails** ("corrupt input packet") | **fails** | **fails** |
| prog.mpg | OK, but languages never existed | **fails**: non-monotonic audio DTS | **fails** |
| prog.vob, clip.evo, clip.mod | OK | **fails** (same cause) | **fails** |
| disc.m2ts | **fails**: FFmpeg cannot put `pcm_bluray` in MKV | refused (PCM) | refused (PCM) |
| wrap.ts | OK, continuous | OK | OK |
| multi.ts | "verified", but **both channels mixed into one file**, channel names dropped | same | same |
| pmtchange.ts | "verified" with **6 tracks instead of 3** (each half-length) | same | same |

[Test, `out/plain/`, `out/cont/`]

### B.3 Full remux (MKV, MP4, M4V, MOV inputs)

| Source → output | Result | Losses found (not caught) |
| --- | --- | --- |
| rich.mkv (with cover art) → MKV | **fails**: "Could not match the Matroska video metadata to all video tracks" (cover art counted as video) | — |
| rich.mkv (text attachment) → MP4/MOV | refused, "Use MKV" (correct under D-032, but see write-back below) | — |
| rich.mkv (cover only) → MP4 | **fails**: track count 6 → 5 | — |
| rich_min.mkv → MKV | OK | **LanguageIETF en-GB/pt-BR → eng/por** on every track; **Segment title replaced** by the TITLE tag when they differ; display size rewritten as 16:9 aspect units (equivalent) |
| rich_noopus.mkv → MP4 | **fails**: forced+hearing-impaired subtitle "changed its disposition" (MP4 reader adds `captions`) | — |
| rich_noopus.mkv → MOV | OK; flags restored by characteristics; crop written as `clap`; colour kept; SEI kept | **en-GB → eng** (no `elng`); no `fiel` for interlaced H.264 |
| rich_min.mkv (Opus) → MOV | **fails late** in FFmpeg ("opus only supported in MP4"), not refused at planning | — |
| rich.mov (timecode track) → MKV / MP4 / MOV | **fails** in all three: MKV refuses the data track; MP4 "no tag for codec none"; MOV crashes `KeyError: 'codec_name'` | — |
| rich_notc.mov (no tmcd track, but a timecode tag) → MP4/MOV | **fails**: FFmpeg creates a new tmcd track, count 3 → 4 | — |
| rich_notc.mov (PCM stereo) → MKV | **fails**: "Track 2 changed its channel layout" (stereo PCM in MKV has no layout) | — |

[Test, `out/remux/`]

### B.4 Join and trimmed join (MKV inputs)

| Case | Result | Differences |
| --- | --- | --- |
| clip + clip → MKV | OK | gains a muxing date (`creation_time` = time of the join) that the source did not have |
| trimmed clip (1–4 s) + clip → MKV | OK; regional languages restored | start offsets of audio move 3 ms and 24 ms (expected from cutting at keyframes) |
| clip + clip → MOV | **fails**: chapter 2 ends 6.035 s instead of 6.208 s (QuickTime chapters end where the next starts; MKV allows a gap) | — |
| a43.mkv + b169.mkv (from the TS halves) → MKV | refused: SAR 16:15 vs 64:45 | — |
| a43.mkv + copy → MKV | OK | — |

The marker SEI survived join (12 = 6 + 6) and trimmed join (9). [Test, `out/join/`]

### B.5 Audio output

rich_noopus.mkv → M4A: **refused**: "would not keep: date_recorded, original_media_type, title, original flag on
audio track 1". All four can be written into M4A (`©nam`, `©day`, a freeform `----` atom or `mdta` key, and the
app's own original-track characteristic, which it already writes for MOV). [Test, `out/audio/`]

### B.6 Metadata edit (tagged copy)

MKV: only the edited title and the app's own tags changed. MOV: the old title stays beside the new one
(FFprobe reads `Test Programme;Edited title`), so some players will show the old title. [Test, `out/meta/`]

### B.7 HDR conversion

hdr.mkv (HDR10 metadata only inside the HEVC stream) → "PQ HDR (no mastering metadata)": the app does not see
in-stream HDR10 metadata, and the outputs would have no container HDR signalling. After writing the container
metadata (B.8), the conversion stopped at its own check: "The HDR staging file for video track 1 changed video side
data" (MKV stores mastering values as floating point; the staging MP4 stores 1/50000 steps; `check_staged_stream`
compares without the rounding that `verify_metadata` applies). [Test, `out/hdr/`; cause by Code]

### B.8 Write-back, proven

| Lost item | Write-back | Proof |
| --- | --- | --- |
| Regional language in MKV | `mkvpropedit FILE --edit track:a1 --set language=en-GB` (MKVToolNix writes both `Language` and `LanguageIETF`) | `mkvmerge -J` shows `language_ietf: en-GB` [Test] |
| Regional language in MP4/MOV | `elng` box in the track's `mdia`; e.g. `MP4Box -lang 2=en-GB FILE` | `elng` present, every track's data hash unchanged [Test]. Recommend the app's own box writer rather than MP4Box, which rewrites the whole file |
| Segment title in MKV | `mkvpropedit FILE --edit info --set title="..."` | [Test] |
| HDR10 container metadata from SEI (MKV) | `mkvpropedit FILE --edit track:v1 --set colour-transfer-characteristics=16 --set colour-primaries=9 --set colour-matrix-coefficients=9 --set max-content-light=1000 --set max-frame-light=400 --set chromaticity-coordinates-red-x=0.68 ... --set white-coordinates-x=0.3127 --set white-coordinates-y=0.329 --set max-luminance=1000 --set min-luminance=0.0001` (values read from the SEI) | FFprobe shows PQ, BT.2020, mastering and light levels; video hash unchanged [Test] |
| HDR10 container metadata (MP4/MOV) | copy from the corrected MKV: FFmpeg writes `colr`, `mdcv`, `clli` | boxes present [Test]; or write the three boxes directly with the app's box writer (not tested) |
| AAC start padding after MKV → MP4 (1024 became 1008 samples) | set the audio `elst` entry to media time 1024 and the true played length | decoded audio identical to the original (hash `70f0b4dc3d`, 96000 samples) [Test, `out/prime/`] |
| Blu-ray LPCM | `ffmpeg -i in.m2ts -map 0 -c copy -c:a:N pcm_s16le` (or `pcm_s24le`); this is a reformat, not compression | decoded samples identical in MKV, MOV and MP4 (`ipcm`) and via mkvmerge [Test, `out/m2ts/`] |
| PS audio timing | see C.2 | [Test] |
| Container aspect hiding a switch (MP4/MOV) | remove `pasp` from the sample entry (or `MP4Box -par 1=none`); for MPEG-2 also possible: one sample entry per shape (`MP4Box -add part1.mp4 -cat part2.mp4`) | per-frame aspect 100 × 16:15 then 100 × 64:45 [Test]. **Apple playback not tested** |
| Timecode (MOV → MKV) | write a `TIMECODE` tag (FFmpeg does this from a `timecode` tag); MKV → MOV: FFmpeg recreates `tmcd` from it | MXF → MKV wrote `TIMECODE` [Test]; the MOV round trip not tested |
| MXF details in MOV | write as QuickTime `mdta` keys (`-movflags +use_metadata_tags`) | not tested; MKV keeps them as tags [Test] |
| Text attachments in MP4/MOV | an ISO item in a file-level `meta` box | not tested |
| M4A tags (title, date, media type, original flag) | `©nam`, `©day`, freeform atom, characteristics | not tested |
| Missing in-stream check | SEI-only and parameter-set-only digests: `-bsf:v h264_mp4toannexb,filter_units=pass_types=6` and `filter_units=pass_types=7\|8` (HEVC: 39\|40 and 32\|33\|34) | equal between MKV source and MOV remux [Test] |

What truly cannot be written, so D-032 applies (ask, or offer another format): an aspect change inside MKV or WebM at
container level; teletext, SCTE-35, ID3 and KLV tracks in MKV/MP4 (but see the sidecar in E.2); DVB subtitles in MP4
(the existing picture-subtitle sidecar/OCR flow applies); MKV chapter end gaps in QuickTime chapters.

### B.9 Faults found (to file as issues; none fixed here)

| # | Fault | Severity | Evidence |
| --- | --- | --- | --- |
| F1 | MKV with cover art cannot be remuxed to MKV (cover counted as a video track) | serious | Test |
| F2 | MKV with cover art → MP4 fails track count | serious | Test |
| F3 | MOV/MP4 with a timecode track fails remux to every output; a timecode tag alone makes FFmpeg add a track and fail | serious | Test |
| F4 | Hearing-impaired subtitle MKV → MP4 fails (reader adds `captions`) | moderate | Test |
| F5 | Stereo PCM MOV → MKV fails "changed its channel layout" | moderate | Test |
| F6 | Opus → MOV not refused at planning; fails in FFmpeg | minor | Test |
| F7 | Join to MOV fails on MKV chapter end gaps instead of noting them | moderate | Test |
| F8 | HDR conversion of an MKV with mastering metadata fails at staging (float vs 1/50000) | serious | Test + Code |
| F9 | HDR10 metadata only in the HEVC stream is not recognised or written to the container | moderate | Test |
| F10 | Metadata edit on MOV adds a second title | moderate | Test |
| F11 | Raw AV1 (`.obu`) fails verification; fix `COMMON_FORM['av1'] = ('-bsf:v', 'filter_units=remove_types=2')` | minor | Test (proven) |
| F12 | FLAC from NUT → MP4 fails data verification (not investigated) | minor | Test |
| F13 | Plain copy leaves out picture subtitles, data tracks and attachments with a log line only, no agreement (against D-032) | serious | Code |
| F14 | M4A export refuses tags it could write (B.5) | moderate | Test |
| F15 | Remux drops regional languages without notice (verification compares 3-letter codes only); #49 covers joins only | serious | Test |
| F16 | Remux replaces the MKV segment title with a differing TITLE tag | minor | Test |
| F17 | Joins add a muxing date that can be mistaken for a recording date (`mkvmerge --no-date`) | minor | Test |
| F18 | AAC start padding 1024 → 1008 samples going MKV → MP4 | moderate | Test (fix proven) |
| F19 | Several programmes mixed into one file; names dropped (`with_program_tags` needs exactly one) | serious | Test |
| F20 | Programme-table change "verified" with duplicated half-length tracks | serious | Test |
| F21 | Aspect switch hidden by container value; plain copy verification passes | serious | Test |
| F22 | Plain-copy verification hashes video without SEI and parameter sets, so their loss is invisible | serious | Code (guard proven) |

---

Issues: F1 #75, F2 #76, F3 #77, F4 #78, F5 #79, F6 #80, F7 #81, F8 #82, F9 #83, F10 #84, F11 #85, F12 #86, F13 #87, F14 #88, F15 #89, F16 #90, F17 #91, F18 #92, F19 #93, F20 #94, F21 #95, F22 #96.

---

## C. The two known failures, and real broadcast and disc streams

### C.1 TS joined across an aspect change: "corrupt input packet" with `-xerror`

**Cause, measured.** `splice.ts` holds 700 packets; as a multiset of (track, SHA-256) they equal `a43.ts` plus
`b169.ts` exactly. The packet FFmpeg flags as corrupt (`__C`, DTS 478800) is byte-identical to the same packet in
`a43.ts`. FFmpeg marks it because the continuity counters restart at the join (FFmpeg flags the PES in progress when a
counter jumps). `-xerror` turns that flag into a fatal error. [Test]

Two further problems are hidden behind it:

- **Timestamps restart** at the join (the second recording starts again at 1.4 s). Without `-xerror`, FFmpeg's
  command-line correction shifts each track by a *different* amount (video +4.0 s, audio +7.97 s and +11.94 s), giving
  a 15.9 s file with the sound out of step. [Test]
- **mkvmerge is not a fix**: it writes the second half with timestamps going backwards and drops one video frame
  (699 of 700). [Test]
- Even when timing is right, the container declares 4:3 for the whole file (C.3).

**Fix that loses nothing (proven).**
1. Find the splice: the first continuity-counter break on any PID. `python3 -I ts_breaks.py splice.ts` reports
   byte 2294164 (the SDT of the second recording). Cutting there gives two files byte-identical to the original
   recordings (`cmp` passes). For 192-byte M2TS the same scan works on the 4-byte-offset packets. A break that is
   not followed by a timestamp jump (C.4, damage) is not a splice.
2. Copy each part as now (each passes the existing plain copy with full verification).
3. Join the parts with the existing Joining code (staged MKV clips). With the same picture shape this already works
   and is verified (a43 + a43). [Test]
4. Across a shape change: MP4/MOV hold it (one sample entry per shape, or no `pasp`; C.3); MKV cannot, so D-032
   applies (and the owner question in E.3). The concat route keeps every packet: `ffmpeg -f concat -i list -c copy`
   gives 8.01 s, 700 packets. [Test]

### C.2 MPG to MP4/MOV: non-monotonic audio timestamps

**Cause, measured.** In `prog.mpg`, audio track 2 has one timestamp step of 0 and one of 5760 (two frames): the
frame that should be at 367800 is given 370680, the time of the next frame, and both packets report the same file
position. The muxer for MP4/MOV rejects equal timestamps (MKV accepts them, so MKV "works" but stores the wrong
time). It happens where a PES packet begins partway through an AC-3 frame; by 13818-1 2.4.3.7 that PES's PTS
belongs to the next frame that starts in it. mkvmerge reads the VOB with a perfect 32 ms cadence and identical audio
bytes. The same fault affects `.vob`, `.evo` and `.mod` here. [Test]

**Fix that loses nothing (proven).**

```
ffmpeg -i in.mpg -map 0 -c copy -bsf:a "setts=ts=if(eq(PTS\,NEXT_PTS)\,PREV_OUTPTS+PREV_OUTDURATION\,PTS)" out.mp4
```

Result: every audio step exactly 1536 samples, audio data hashes identical to the source, MP4 written. [Test,
`out/ps/st_prog.mp4`] To be safe the app should apply it only to constant-frame-length audio (AC-3, E-AC-3, MP2,
DTS core, LPCM), compute the expected timeline first, and verify afterwards that only the duplicated timestamps
changed and each lies on the frame grid between its neighbours.

Do **not** use mkvmerge for MPEG-1 system streams: it found only the video in `prog.mpg` and dropped both AC-3
tracks without error. [Test]

### C.3 Aspect switches (broadcast and spliced)

`continuous.ts` (switch at 4 s, no splice) is copied and verified, but all outputs show 200 frames at 16:15 instead
of 100 at 16:15 and 100 at 64:45. Removing `pasp` from the MP4 brings back the switch; for MPEG-2, GPAC's `-cat`
writes two sample entries with their own `pasp` (16:15 and 64:45). For H.264, GPAC converted to `avc3` (parameter
sets in the stream) and kept one `pasp`, which still has to be removed. Deleting MKV display size makes FFmpeg assume
square pixels (the Matroska default), which is wrong, so MKV must keep one declared shape. [Test]

Not tested: whether Apple's players (AVFoundation) follow a mid-stream SPS or sequence-header change without `pasp`,
or switch between sample entries. This must be checked before the MP4/MOV fix is called done (a short AVFoundation
script that reads each sample's format description can do it without the app).

### C.4 What real broadcast and disc streams additionally need

| Need | Finding | Plan |
| --- | --- | --- |
| Several programmes | all tracks of all programmes put in one file; names lost [Test] | list programmes; one output per programme by default, or the user picks; each keeps its channel name and provider |
| Damaged packets | the damaged frame is still delivered whole, flagged; counts match the clean file [Test] | copy as received (nothing removed or repaired), report the times; replace `-xerror` for TS with an allow-list check of FFmpeg's warnings so every other error still stops the job |
| Timestamp wrap | handled; `wrap.ts` copied continuously [Test] | keep a test |
| Programme-table changes | 6 tracks instead of 3 [Test]; `-merge_pmt_versions 1` keeps 3 tracks but the timing jump gives 15.9 s [Test] | treat as a splice (C.1): segment at the change and join |
| LPCM (Blu-ray, DVD) | FFmpeg cannot copy `pcm_bluray` into MKV; lossless reformat proven (B.8) [Test] | reformat to standard PCM with a decoded-sample check; same for `pcm_dvd` (not tested) |
| PGS | FFmpeg copies to MKV; MP4/MOV use the existing PGS sidecar/OCR flow [Doc/Code] | route TS/M2TS through the full remux workflow, not the plain copy |
| TrueHD with AC-3 core on one PID | FFmpeg and mkvmerge expose both [Doc] | keep both tracks; not tested (cannot be generated here) |
| Teletext, SCTE-35, ID3, KLV | MKV and MP4 cannot hold them [Test]; no teletext decoder in this FFmpeg | keep in a sidecar `.ts` with only those PIDs (`-map 0:d? -map 0:s? -c copy -f mpegts`), plus D-032 notice |
| EPG, channel, broadcast time | not carried by FFmpeg or MKVToolNix [Doc] | parse SDT, EIT and TDT/TOT (small, fixed formats) and write title, description, genre, channel and broadcast date as tags |
| Blu-ray languages and chapters | not in `.m2ts` [Std] | accept `.mpls` through mkvmerge (languages, chapters, multi-clip playlists) |
| DVD languages and subtitle colours | not in `.vob` [Std] | read the matching `.IFO` (FFmpeg's `dvdvideo` reader is not in this build; a small IFO reader or the user's choice) |

---

## D. Further input formats

Tested with the app's plain copy (`out/fmt2/`):

| Format | MKV | MP4 | MOV | Recommendation |
| --- | --- | --- | --- | --- |
| `.m2t` (TS) | OK | OK | OK | add, with `.tp`, `.trp` (same format; not separately tested) |
| `.evo` (HD DVD PS), `.mod` (camcorder PS) | OK | fails (C.2) | fails | add with the C.2 fix; also `.evob`, `.tod`, `.vro` (same family; not tested) |
| `.wtv` (Windows Media Center) | OK | OK | OK | add |
| `.f4v` | OK | OK | OK | add |
| `.divx` (AVI) | OK | OK | OK | add |
| `.dv` | OK | refused | refused; FFmpeg's own DV-in-MOV copy also failed ("fps 60000 is too large") | add for MKV |
| `.mxf` | OK, all MXF tags kept | refused (PCM) | refused until details are written back (B.8) | add (already accepted; finish write-back) |
| `.nut` | OK | fails (F12) | refused (FLAC) | add for MKV |
| `.ivf` (VP9) | OK | OK | refused | add; also AV1 in IVF |
| `.obu` (AV1) | fails (F11) | fails | refused | add with the F11 fix (proven); also `.av1` |
| `.w64` | OK | refused | OK | add, with `.rf64` and `.bwf` (not tested) |
| `.rmvb` | FFmpeg cannot put RealVideo in MKV | — | — | only through mkvmerge, which lists RealMedia (not tested); low priority |
| `.mpls` (Blu-ray playlist) | — | — | — | add through mkvmerge (cannot be generated here) |
| `.sup`, `.idx`/`.sub` | — | — | — | accept as subtitle sidecars to add to a video (mkvmerge reads both) |

MP4 and PCM: FFmpeg writes PCM into MP4 as `ipcm` (ISO/IEC 23003-5) with identical samples [Test]; whether Apple
players read it is not tested, so keep refusing PCM in MP4 until checked.

Also wanted by D-045 and #71: Joining, Metadata and the trim player do not accept TS-family inputs. Joining can take
them by staging each to MKV first (the TS splice fix already needs this).

---

## E. Build plan

Tiers follow D-001 of MeedyaDL and the workstation rules: building on Sonnet (or Haiku for mechanical steps) at medium
effort; every review and check on Opus. "Risky" means a fault could lose or misplace data or sync.

### E.1 Steps, in order

| # | Step | Type | Checks |
| --- | --- | --- | --- |
| 1 | **Inventory check for every path.** Add a generic before/after comparison (like `inventory.py`) to the verification of remux, plain copy, join and audio output: field order, chroma location, crop, display unit, colour, HDR, IETF languages, flags, names, codec delay, edit lists, programmes, tags, chapters, attachments. Unexplained differences become D-032 notices. Also add the SEI-only and parameter-set-only digests (F22). | risky (central) | the generated fixtures here as tests; each known loss in B must be reported, not passed |
| 2 | Quick fixes: F11 (AV1 form), F6 (refuse Opus in MOV at planning), F5 (stereo/mono PCM equivalence), F4 (HI ↔ captions equivalence in MP4), F17 (`--no-date`) | mechanical | unit tests; rerun the matching B cases |
| 3 | F1, F2 (cover art), F10 (MOV title replace), F16 (segment title) | mechanical | rich.mkv and rich.mov cases |
| 4 | Write-backs: regional languages (MKV via mkvpropedit, MP4/MOV `elng` via the app's box writer), AAC `elst` start padding (F18), M4A tags (F14) | moderate | decoded-audio hash equal; `elng` present; data hashes unchanged |
| 5 | Timecode (F3): carry `tmcd` start time as MKV `TIMECODE` tag; MP4/MOV keep the track; refuse nothing silently | risky | rich.mov to all three outputs and back |
| 6 | HDR: read HDR10 SEI when the container lacks it and write container metadata (F9); quantise in `check_staged_stream` (F8) | risky | hdr.mkv to MKV/MP4; HDR conversion completes; values equal within 1/50000 |
| 7 | TS/PS plain copy: replace `-xerror` for TS-family inputs with a warning allow-list; report damaged packet times; PS audio timestamp repair (C.2) with predicted-timeline check; LPCM reformat with decoded check; route PGS-bearing TS/M2TS through the full workflow | risky | splice-free damaged.ts, prog.mpg/vob/evo to MP4/MOV, disc.m2ts to all |
| 8 | TS segmentation: find splices and programme-table changes (`ts_breaks.py` logic plus a timestamp jump test), cut at the exact packet, copy each part, join with the existing Joining code | risky | splice.ts, hsplice.ts, pmtchange.ts: all packets present once, sync per part, durations add up |
| 9 | Programmes: list them; one output per programme by default; names per programme (F19) | moderate | multi.ts |
| 10 | Aspect switches: detect from sequence headers/SPS; MP4/MOV: no `pasp` (H.264/HEVC) or one sample entry per shape (MPEG-2); MKV: notice per D-032 and E.3 | risky | continuous.ts and splice.ts; **Apple playback check** before release |
| 11 | Broadcast SI write-back: SDT, EIT, TDT/TOT → title, description, genre, channel, broadcast date | moderate | synthetic EIT/TDT sections as unit tests (FFmpeg does not write EIT) |
| 12 | Sidecar for teletext, SCTE-35, ID3, KLV and other PIDs MKV/MP4 cannot hold; consent per D-032 (F13) | moderate | sidecar packet hashes equal the source PIDs |
| 13 | New inputs (D): TS/PS variants, `.wtv`, `.f4v`, `.divx`, `.dv`, `.nut`, `.ivf`, `.obu`/`.av1`, `.w64`/`.rf64`/`.bwf`; then `.mpls` via mkvmerge; TS family in Joining, Metadata and trim player | mechanical, then moderate | the `gen3.sh` files; one real Blu-ray playlist by the owner |
| 14 | Joining across picture shapes for MP4/MOV only (after step 10's Apple check) | risky | a43 + b169 to MOV, per-part shape kept |

Steps 1 to 4 are independent of the TS work and can ship first. Each step: Opus review, then the owner's usual
release gates (PRs, merges and releases stay with the owner).

### E.2 Settled from the owner's principles (no question needed)

- **Damaged recordings** are copied exactly as received and the damaged times are listed (never lose; change
  nothing when unsure).
- **Several programmes**: one output per programme by default; the user may pick only some (keeps everything).
- **Data the output cannot hold** (teletext, ad markers, timed ID3, KLV): kept in a sidecar `.ts` by default, with a
  setting to leave it out; the D-032 notice still names it.
- **Broadcast guide data and broadcast time** are written as tags because they would otherwise be lost (D-046);
  an existing title is never overwritten.
- **Joining across picture shapes** is allowed only where the output can hold both shapes (MP4/MOV, after the Apple
  check), in line with D-043's rule against putting two settings under one.
- **PS audio timing repair** changes only timestamps proven wrong (duplicates on a fixed frame grid), never data.

### E.3 Question for the owner

**When a recording switches picture shape (for example 4:3 adverts inside a 16:9 programme) and the user chooses
MKV, which shape should the MKV file declare?**

Background: the switch is always kept inside the picture data. But MKV can record only one shape for the whole
video, and most players follow that one value, so the part with the other shape is shown stretched or squashed. MP4
and MOV can follow the switch (shown in testing; Apple's players still to be checked). Either way the user is told
before saving and offered MP4 or MOV (D-032).

- **A. The shape of the first part** (what happens today). Simple, but recordings often start with adverts or a
  trailer, so the main programme may be the one shown wrongly.
- **B. The shape that covers most of the running time.** Usually the main programme looks right; the shorter parts
  are distorted.
- (Declaring no shape is not an option: MKV then means square pixels, and every part looks wrong.)

Recommendation: **B**, with the notice naming the times shown in the other shape.

---

## Files

All in this folder: `report.md` (this document), `gen.sh`, `gen2.sh`, `gen3.sh`, `harness.py`, `dbg_remux.py`,
`inventory.py`, `ts_breaks.py`, `meta_edit.py` (unused stub), `*_packets.csv` (packet listings for the splice
proof), `gen/` (generated inputs), `out/` (outputs by path: `plain`, `splice`, `fix`, `ps`, `m2ts`, `remux`, `join`,
`audio`, `meta`, `hdr`, `prime`, `cont`, `fmt2`), `logs/` (worker run logs).

**Terminal line (2 December 2026):** built in `a25492d`, `3fb9ea0`, `e4e0e09`, `6e54a7d`, `808c3af`, `9b43f0a`, `b35c9a5`, `6738c6d`, `1e0d1e8`, `d509539`, `3d8ba57`, `754a1ee`, `17540a3`, `6cdc0e0`, `7ea0418`, `6ea2b07`, `653a07b`, `8643233`, `d63624e` (E.1 steps 1 and 4 to 14, packages P24 to P38, with D-087 to D-090; not yet independently reviewed as a whole). Not built, and tracked: Blu-ray playlists and `.wtv` (#180), tagging a television recording (#182), joins across shapes beyond whole clips (#191), program streams in Joining (#192), HDR10 details left over (#193), spatial and 360-degree joins (#194). This document is history and is no longer kept up to date.
