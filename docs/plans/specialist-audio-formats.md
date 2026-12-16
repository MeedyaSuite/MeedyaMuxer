Status: Study done 6 Dec 2026; point-in-time, not maintained; decisions in D-226..D-229 and issues #335-#346, #350

# Specialist audio formats for MeedyaMuxer: what to support, and how far

Research and planning only, 6 December 2026, one pass. Model: Opus. Nothing in the repository was changed; every test file was
made in `/private/tmp/claude-501/s/905453578315/scratchpad/audiofmt/` (scripts in `audiofmt/scripts/`, outputs in `audiofmt/t/`).
Checked against the `MacRemuxHelper-apac` checkout read-only (decisions D-002, D-012, D-018, D-026, D-027, D-030, D-033, D-046,
D-051, D-066, D-069, D-082, D-094, D-109, D-117, D-155; `docs/plans/remux-trim.md` sections 3 and 8; `src/engine/remux_helper.py`
`is_spatial_audio`, `is_ambisonic`, `needs_spatial_render`, `iamf_groups`; `src/apple/MacRemuxHelperApp.swift` `MediaTypes`).

## 1. The short answer

Yes, several are worth adding, but almost all of them only as **identify and copy**. For a remux, join and trim tool the real
work is (a) naming the format correctly, (b) never damaging or silently relabelling it, and (c) refusing with the reason when it
cannot be kept. Decoding and encoding of the new immersive formats is blocked by licences or by missing open software, not by
effort.

What matters most, in order:

1. **Ambisonics: a fault exists today.** FFmpeg drops the MP4/MOV `SA3D` box (the marking that says "this 4-channel track is
   ambisonic") on every copy, and mkvmerge does too. An ambisonic AAC track in MP4 (the YouTube 360 form) is reported by FFmpeg
   as ordinary **quad** surround, so the app's `is_ambisonic` misses it and a remux silently turns it into quad surround. An
   ambisonic PCM track in a MOV made without `SA3D` becomes **4.0** after a copy to MP4. Measured, section 3. D-046 already says
   what to do (write the lost detail back), so this needs building, not a decision.
2. **IAMF / Eclipsa Audio: identify and copy work today in MP4; MKV silently loses it.** FFmpeg 9.1 copies IAMF between MP4 and
   raw `.iamf` and keeps its groups through a trim, but a copy to MKV succeeds with exit code 0 and quietly leaves plain Opus
   (the IAMF structure is gone). The app already checks `iamf_groups` before and after a remux and would stop, so the gap is to
   refuse earlier with a clear reason, and to offer MP4 only. Decode (render to speakers) and encode need libiamf/iamf-tools,
   which pull in Fraunhofer FDK AAC code: conflicts with D-117 (decision 1 below).
3. **MPEG-H 3D Audio (incl. Sony 360 Reality Audio), Dolby AC-4 (incl. Immersive Stereo), DTS-UHD (DTS:X Profile 2), IAB**:
   identify with MediaInfo, copy MP4 to MP4 only after a measured test, otherwise refuse. No usable open decoder for the
   closed-source app (MPEG-H: FDK licence, FFmpeg marks it nonfree; AC-4, DTS-UHD, IAB: nothing open). No sample files can be
   made without commercial encoders, so all of this stays unverified until the owner supplies real files.
4. **Production masters (Dolby Atmos ADM BWF, ADM/S-ADM, Dolby E in PCM, IEC 61937 DTS/AC-3 in WAV)**: identify and protect.
   FFmpeg throws away the ADM chunks (`axml`, `chna`) on any rewrite of a WAV, and any change to PCM that carries Dolby E
   destroys it. These should be refused for conversion and trim, copied only as whole files.
5. **Hi-res and lossless archival (DSD in DSF/DFF, WavPack, TTA, Monkey's Audio, TAK, MPEG-4 ALS)**: WavPack and TTA copy into
   MKV byte for byte today (measured). DSD, Monkey's Audio and TAK cannot be copied into any container the app writes; they can
   only be converted (decision 2 below).
6. **MQA**: identify only, from tags; MediaInfo 26.10 does not detect it (no MQA strings in the binary).

Drop as irrelevant to a file remux/join/trim tool: Dante, AES67, SMPTE ST 2110-30/31 and AES3 as live transports (their file
forms, SMPTE 337M and 302M, are covered), Dolby MAT (an HDMI carriage, not a file format), DAMF (Dolby's three-file production
set read only by the Dolby Renderer), aptX, SBC and LC3 (Bluetooth codecs), PHASE and ModelIO (Apple rendering engines, not file
formats), Speex, AMR and RealAudio beyond identification.

## 2. What was tested, and an important correction about "bundled FFmpeg 9.0.2"

- The app bundles **FFmpeg 9.0.2 only as `ffmpeg-fdk`**, a minimal LGPL build used for FDK AAC encoding
  (`--disable-autodetect --disable-gpl ... --enable-libfdk-aac`, no libopus, no ffprobe). All other work uses the **external
  FFmpeg** (README: Homebrew `ffmpeg-full` recommended). On this Mac `ffmpeg-full` is **not installed**; the FFmpeg actually found
  is Homebrew **FFmpeg 9.1** (`/opt/homebrew/bin/ffmpeg`, with libopus, lame, x264/x265, AudioToolbox; no libiamf, no
  libmpeghdec, no liblc3). All capability tests below are on 9.1. A diff of the audio codec lists showed 9.0.2 and 9.1 equal for
  every format in this report except: 9.1 adds a `dsd_msbf` encoder and some ADPCM decoders. `ffmpeg-full` 9.1 adds libvorbis,
  opencore-amr, speex, libsoxr (from its Homebrew dependency list) and nothing for IAMF, MPEG-H, AC-4 or LC3.
- MediaInfo 26.10 (`Contents/MacOS/mediainfo`), mkvmerge 104.0 (Homebrew copy, same version as bundled), macOS 27.2
  AudioToolbox (format lists read with a small Swift program, `audiofmt/scripts/fmts.swift`).
- Test files generated: IAMF (Opus and FLAC substreams, channel-based stereo and scene-based first-order ambisonic) in raw IAMF
  and MP4; first-order ambisonic in Opus mapping family 2 (MKV, MP4, Ogg), AAC (MP4, MOV), FLAC (MP4, MKV), PCM (MOV, WAV, CAF,
  W64, MKV), WavPack (MKV); MP4 and MOV with an `SA3D` box injected by `audiofmt/scripts/add_sa3d.py`; FuMa B-format `.amb` and
  AmbiX-style WAV (`mk.py`); a DSD64 DSF made by a simple 1-bit modulator (`mk.py`); WavPack and TTA 96 kHz; DTS wrapped as
  IEC 61937 inside a WAV.
- Not tested (no way to make a sample without commercial encoders): MPEG-H, AC-4, DTS-UHD, DTS:X, IMAX Enhanced, IAB, Dolby E,
  ADM BWF Atmos masters, MQA, xHE-AAC (Apple's AudioToolbox lists USAC as **decode only**: `afconvert -d usac` failed with
  `fmt?`), Opus mapping family 3 (Homebrew libopus answers "request not implemented"), WavPack hybrid with a `.wvc` correction
  file, Monkey's Audio, TAK, DST-compressed DFF, real APAC with video.

## 3. Measured results

| Test | Result |
|---|---|
| IAMF made by FFmpeg 9.1 (`-stream_group type=iamf_audio_element/iamf_mix_presentation`, Opus or FLAC) | Works; raw `.iamf` and MP4. |
| IAMF MP4 → MP4 copy, raw → MP4, trim `-ss 0.5 -t 1` copy | Groups kept (ffprobe shows Audio Element and Mix Presentation). Playback correctness after the trim not checked (no renderer). |
| IAMF MP4 → MKV copy | **Exit 0, IAMF groups gone, plain Opus left.** Silent loss in FFmpeg; the app's after-check (`iamf_groups`) would catch it. |
| IAMF MP4 → MOV | Refused by FFmpeg ("opus only supported in MP4"). |
| IAMF decode by FFmpeg | Decodes each substream separately; no mix presentation is applied (no renderer). Not a correct "decode" of a multi-substream mix. |
| mkvmerge reading IAMF MP4 | No tracks found. |
| MediaInfo on IAMF MP4 | `IAMF`, commercial name `Eclipsa Audio`, `iamf-Opus`, profile `Simple Profile`. Raw `.iamf`: format only. Does not say channel-based or scene-based. |
| Ambisonic Opus, mapping family 2 (first order) | Marking kept in MKV, MP4, Ogg, and through FFmpeg and mkvmerge copies. MediaInfo shows 4 channels and **no** ambisonic label. |
| Ambisonic AAC or FLAC encoded by FFmpeg | Silently written as **quad** (FLAC warns "incorrect channel layout"). |
| Ambisonic PCM, MOV without `SA3D` | ffprobe `unknown`; a copy to MP4 becomes **4.0**. |
| Ambisonic PCM to MP4 | FFmpeg refuses loudly (exit 234, "unsupported channel layout ambisonic 1"). Safe. |
| MP4/MOV with `SA3D` | MediaInfo reads it ("Ambisonics (W X Y Z)"). FFmpeg reads it for PCM (`ambisonic 1`) but reports **quad** for AAC. **Every FFmpeg copy (MP4, MOV, MKV) drops `SA3D`; mkvmerge drops it.** FFmpeg 9.1 never writes `SA3D`. |
| FuMa `.amb` (ambisonic B-format GUID) and AmbiX WAV (channel mask 0) | FFmpeg: plain 4-channel PCM, layout unknown. MediaInfo: shows the GUID, does not name it ambisonic. The app would need to read the GUID itself. |
| DSF (DSD64) | FFmpeg reads (`dsd_lsbf_planar`; reports the rate as 352800, i.e. bytes, not 2.8224 MHz) and decodes to PCM. Copy into MKV or MP4 refused (no codec ID). No DSF/DFF muxer. mkvmerge: "could not be recognized". MediaInfo: DSF, DSD, 2822400 Hz. The new 9.1 `dsd_msbf` encoder has no file format to write into. |
| WavPack, TTA | Encode and decode in FFmpeg; copy to MKV is byte-identical (decoded MD5 equal); MP4/MOV refuse. mkvmerge: `A_WAVPACK4`, `A_TTA1`. |
| DTS inside WAV (IEC 61937, "DTS-CD/DTS-WAV") | FFmpeg and MediaInfo both detect DTS, 6 channels; copy to MKV gives a proper DTS track. |
| AudioToolbox (macOS 27.2) | Decodes: AAC family, **USAC (xHE-AAC)**, AC-3, E-AC-3, ALAC, FLAC, Opus, Vorbis, AMR, **APAC**. Encodes: AAC family, ALAC, FLAC, Opus, **APAC**. No AC-4, MPEG-H, DTS, TrueHD, IAMF. |
| MediaInfo 26.10 strings | Has AC-4 (presentations, Immersive Stereo), MPEG-H 3D Audio, DTS-UHD/"DTS:X P2", IMAX Enhanced ("DTS-HD MA + IMAX Enhanced"), IAB, ADM, S-ADM, Dolby Atmos Master/ADM profile, Dolby E (incl. ADM/S-ADM emission profile), DSD/DSDIFF/DST, IAMF/Eclipsa Audio, APAC, USAC/xHE-AAC, MPEG-D DRC/loudness, binaural flags, Ambisonics. **No MQA, no Auro-3D.** |
| FFmpeg 9.1 codec IDs without a decoder | `ac4`, `mpegh_3d_audio`, `apple_apac`, `lc3`. **No codec ID at all** for DTS-UHD (`dtsx`) or IAB. libavformat knows `mhm1`, `ac-4`, `apac`, `iamf`, `SA3D`, `bext`, but not `axml` or `chna` (ADM). |

## 4. The formats, one table

Key: **FF** = external FFmpeg 9.1 (9.0.2 the same unless said); **MI** = MediaInfo 26.10; **MKVT** = MKVToolNix 104.0; **Apple** =
AVFoundation/AudioToolbox on macOS 27. Tier: **I** identify, **C** copy (remux/join/trim), **D** decode, **E** encode.
"Now" = what the app does today, from the code and D-155.

### 4a. Object-based and next-generation immersive

| Format | FF | MI | MKVT | Apple | Open software to fill gaps, licence | Recommendation | Effort | Test files |
|---|---|---|---|---|---|---|---|---|
| **IAMF / Eclipsa Audio** (AOM; substreams Opus, AAC-LC, FLAC or PCM; channel-based, scene-based ambisonic, up to 7.1.4 and binaural; MP4 `iamf`, raw OBU) | Demux/mux raw IAMF and MP4, stream groups; decodes substreams but does not render the mix; MKV copy silently strips it; no MOV | Yes (format, Eclipsa name, substream codec, profile) | Cannot read IAMF MP4 | No | **libiamf** (decoder and renderer incl. binaural; BSD-3-Clause-Clear + AOM patent licence; spec v2.0.0 approved 24 Aug 2026) but builds **fdk-aac-free** for AAC substreams by default. **iamf-tools** (encoder, decoder, ADM-BWF input; BSD-3-Clause-Clear) pulls in **fdk_aac** (Android `external/aac`) in its Bazel module. Both conflict with D-117 unless built without AAC (not confirmed possible). | **I + C now** (MP4 and raw only; refuse MKV/MOV before writing, with the reason; trim refused until pre-roll and parameter blocks are checked, as D-155 says). **D/E: decision 1.** | I+C: S. D via libiamf without AAC: L. E: L | Yes: FFmpeg makes Opus/FLAC/PCM IAMF, channel and scene based. AAC-substream IAMF, real YouTube/Samsung files: none. |
| **MPEG-H 3D Audio** (incl. **Sony 360 Reality Audio**, Korean ATSC 3.0 and Brazilian TV; MP4 `mha1/mhm1`, MHAS in TS) | Codec ID only, no decoder (libmpeghdec wrapper exists but is in FFmpeg's **nonfree** list) | Yes | Unknown (no sample) | No | Fraunhofer **mpeghdec** (FDK licence, same problem as D-117); Ittiam **libmpegh** (LC profile levels 3–4, BSD-3-Clause-Clear, but its disclaimer says patent licences may be needed; maintenance not promised) | **I + C (MP4 to MP4 only, after a real sample is measured)**; refuse otherwise (already refused for trim). No D/E. | I: S. C: S once a sample exists | None can be made. Fraunhofer publishes conformance streams (unverified availability). |
| **Dolby AC-4** (incl. **IMS**, Immersive Stereo; ATSC 3.0, DVB, some streaming; MP4 `ac-4`, raw `.ac4`) | Codec ID and raw demux/mux; no decoder | Yes (presentations, IMS, roles) | Unknown | No | None open | **I + C** (raw and MP4 already accepted as inputs); refuse trim (D-155) and conversion | S | None. |
| **DTS-UHD / DTS:X Profile 2** (streaming DTS:X, IMAX Enhanced streaming; MP4 `dtsx`) | **No codec ID**; FFmpeg cannot even name the track | Yes ("DTS:X P2", DTS-UHD) | Unknown | No | None open | **I** from MediaInfo; refuse remux of the track (FFmpeg treats it as unknown data). New detection rule: `codec_tag_string == 'dtsx'` or MediaInfo DTS-UHD. | S | None. |
| **IAB** (SMPTE ST 2098-2 Immersive Audio Bitstream; Dolby Atmos/DTS:X cinema in IMF and DCP MXF) | No codec ID | Yes (in MXF) | No | No | None suitable | **I only**; refuse (cinema masters, not a consumer delivery) | S | None. |
| **Apple APAC** (and Apple Spatial Audio in MOV/MP4/M4A/CAF) | Codec ID, no decoder | Yes | Unknown | Decode and **encode** (AudioToolbox) | Apple only | Unchanged: D-026 and the T8 Apple route. | — | Existing `apac_fixture.swift`. |
| **ASAF** (Apple Spatial Audio Format, production) | — | Not seen | — | Unknown | — | Unchanged: D-026 (wait for a real file). | — | None. |
| **Dolby Atmos** in TrueHD and E-AC-3 JOC; **DTS:X**; **IMAX Enhanced** (DTS-HD MA/HRA + IMAX); **Auro-3D** | As today | Atmos, DTS:X, **IMAX Enhanced** yes; Auro-3D no (D-051/D-066) | Copy | E-AC-3 decode (bed only) | — | Already covered (D-012, D-018, D-051, D-155). **Add**: show "IMAX Enhanced" from MediaInfo next to the DTS label (I only, S). | S | IMAX Enhanced: none. |

### 4b. Scene-based (ambisonics)

| Format | FF | MI | MKVT | Apple | Gap fillers | Recommendation | Effort | Test files |
|---|---|---|---|---|---|---|---|---|
| **Opus mapping family 2** (AmbiX, orders 1–3, optional 2 extra stereo channels) | Full: encode (libopus), decode, copy keeps marking in MKV/MP4/Ogg | 4 channels, no ambisonic label | Keeps it | Opus decode; family 2 rendering unknown | — | **C (already works); I**: read the mapping family from `OpusHead` (byte 18) so the Run Log can say "ambisonic"; D-094 pre-roll rules apply | S | Yes (made). |
| **Opus mapping family 3** (projection, higher-order with demixing matrix) | Decoder support unconfirmed; Homebrew libopus refuses to encode it | Unknown | Unknown | Unknown | libopus built with ambisonics support (BSD-3-Clause) | **I + C** only; refuse conversion | S | Not made here. |
| **MP4/MOV `SA3D`** (Google spatial-media; YouTube 360/VR) on AAC, PCM, Opus | Reads it (PCM only; AAC shows quad); **never writes it; every copy drops it** | Reads it | Drops it | Unknown | Google `spatial-media` injector (Apache-2.0) as a reference; a 36-byte box is easy to write ourselves (done in `add_sa3d.py`) | **I + C with write-back (D-046)**: detect `SA3D` from the source's own boxes (not ffprobe's layout), write it back into MP4/MOV outputs, check it after. MKV output of a non-Opus ambisonic track cannot carry the marking: list it as a loss needing approval (D-082 pattern). Plan item T5 already names this. | M | Yes (made). |
| **MOV/CAF channel layout tag** `HOA_ACN_SN3D` / `HOA_ACN_N3D` (Apple) | FFmpeg writes "unknown" for an ambisonic layout in MOV/CAF | PCM 4 ch, no label | — | AudioToolbox knows the tags | — | **I**: read the `chan` layout tag; same write-back as SA3D for MOV | S–M | Can be made with AudioToolbox (not done). |
| **WAV ambisonics**: FuMa `.amb` (B-format GUID), AmbiX WAV (mask 0) | Plain PCM, no label | Shows GUID only | — | — | — | **I**: read the GUID; mask-0 AmbiX is indistinguishable from unlabelled 4-channel, so "possibly ambisonic" only. Protect from down-mixing and from "speaker layout" conversions. | S | Yes (made). |
| Ambisonics inside **IAMF** (scene-based element) | As IAMF | IAMF only | — | — | — | Covered by IAMF row. | — | Yes (made). |
| Ambisonics in **AAC/FLAC/PCM in MKV** | No marking exists in Matroska for these | — | — | — | — | Cannot be marked; only Opus family 2 or IAMF carry it in MKV. Say so in the guide. | — | — |

### 4c. Matrixed and extension flags

Already decided in D-155: Dolby Surround, Pro Logic, Surround EX, Dolby Headphone, DTS-ES, DTS 96/24, DTS-HD extensions are read
from the packets; Neo:6, Neo:X, Virtual:X, Headphone:X, Circle Surround and Logic 7 carry no flag and rely on byte-for-byte packet
proof. Nothing new to add. **Binaural** (MediaInfo can report "Binaural" for AC-4 IMS, MPEG-H and IAMF) should be shown when
MediaInfo says so (I, S).

### 4d. Broadcast, production and archival

| Format | FF | MI | MKVT | Apple | Recommendation | Effort | Test files |
|---|---|---|---|---|---|---|---|
| **ADM BWF / Dolby Atmos ADM master** (WAV/RF64/BW64 with `axml` + `chna`, up to 128 channels) | Reads the PCM; **ignores and drops `axml`/`chna`** on any rewrite; keeps `bext` only with `-write_bext 1` | Yes (ADM, Dolby Atmos Master profile) | Drops | — | **I + whole-file copy only**; refuse trims, joins and any conversion (positions of objects would be lost). The app already accepts `.wav/.rf64/.bwf`, so detection is the important part. | S (detect and refuse); L (keep ADM in a trim: rewrite `axml` timing) — not recommended | ADM BWF can be made with EBU's `libadm`/`libbw64` (Apache-2.0) or iamf-tools' samples; not done. |
| **S-ADM** (serial ADM in SMPTE ST 2116 / 2127, MXF and SDI) | No | Yes | No | — | **I only** | S | None. |
| **Dolby E** (in PCM: WAV, MXF, AES3 via SMPTE 337M) | Decodes (`dolby_e`, via `s337m` demux); no encoder | Yes | — | — | **I + protect**: never convert, resample, change gain or trim the carrying PCM (a cut breaks the frame; any change destroys it). Whole-file copy only. | S | None (no encoder). |
| **IEC 61937 in WAV** (DTS-CD, AC-3 WAV) | Detects and unwraps to DTS/AC-3 | Yes | — | — | **C (as the inner format)**; make sure the PCM is never treated as audio for conversion. Already safe in measurement. | S (test + guide) | Yes (made, DTS). |
| **SMPTE 302M** (PCM in MPEG-TS) | Decode and encode | Yes | — | — | Treat as PCM; TS input is already accepted | — | Can be made. |
| **MXF audio** (OP1a/OP-Atom, IMF ST 2067 PCM tracks) | Demux/mux | Yes | No | No | **I + C (to MKV/MOV)** as today (MXF is already an input); IMF packages (CPL + many MXF) out of scope | — | Can be made with FFmpeg. |
| **CAF** | Demux/mux | Yes | — | Full | Already an input; consider CAF as an output only for APAC/ambisonic audio-only results (Apple route) | S | Yes. |

### 4e. Hi-res and lossless archival

| Format | FF | MI | MKVT | Apple | Copy into app outputs | Recommendation | Effort | Test files |
|---|---|---|---|---|---|---|---|---|
| **DSD** (DSF, DSDIFF `.dff`, DST-compressed DFF; SACD ISO out of scope) | Decode to PCM (incl. DST); no muxer | Yes (DSF, DSDIFF, DST) | No | No | **None**: no DSD codec ID in MKV or MP4 | **I**; conversion to PCM/FLAC only by choice (decision 2). Show the true rate (2.8224 MHz, not FFmpeg's 352800). | I: S; convert: M | DSF made; DFF/DST none. |
| **WavPack** (`.wv`, hybrid `.wvc`) | Decode and encode (no hybrid, no DSD encode) | Yes | `A_WAVPACK4`; hybrid correction data unconfirmed | No | MKV (byte-identical, measured) | **I + C to MKV**; add `.wv` input. A hybrid file without its `.wvc` is lossy: detect and say so. | S | Plain made; hybrid none. |
| **TTA** | Decode and encode | Yes | `A_TTA1` | No | MKV | **I + C to MKV**; `.tta` input already listed | S | Made. |
| **Monkey's Audio** (`.ape`) | Decode only | Yes | No | No | None | **I**; convert by choice (decision 2) | S | None (no encoder). |
| **TAK**, **MPEG-4 ALS**, **OptimFROG**, **Shorten**, **WMA Lossless**, **RealAudio Lossless** | Decode (OptimFROG: no) | Yes | No | No | None (WMA Lossless: ASF only) | **I**; convert by choice | S | None. |
| **FLAC, ALAC, PCM to 32-bit/384 kHz** | Full | Yes | Yes | Yes | As today | Unchanged | — | — |
| **MQA** (inside FLAC/WAV) | No | **No** | — | No | Copies untouched as FLAC | **I only, from tags** (`MQAENCODER`, `ENCODER` containing "MQA"; unconfirmed whether all MQA files carry them). Warn that any conversion, resampling or gain change destroys the MQA signal. Bitstream detection tools exist but their licences were not checked. | S | None. |

### 4f. Other codecs

| Format | FF | MI | Apple | Recommendation |
|---|---|---|---|---|
| **xHE-AAC (MPEG-D USAC)**, with **MPEG-D DRC** loudness (MP4 `ludt`) | Native AAC decoder; USAC decode claimed since FFmpeg 7.1 (not re-verified, no sample) | Yes (USAC, xHE-AAC, DRC) | Decode only | **I + C** (it is AAC in MP4; check that the loudness box survives, D-046). Audible, Apple Music and Netflix use it. |
| **Opus, Vorbis** | Full | Yes | Decode (Opus encode) | Unchanged (D-094). |
| **Speex, AMR-NB/WB, LC3** | Decode (LC3 needs liblc3, not built) | Yes | AMR decode | **I** only; copy where the container allows. Low priority. |

## 5. Suggested order

| # | Package | Tier | Effort | Why first |
|---|---|---|---|---|
| 1 | **Ambisonic marking**: read `SA3D`, MOV/CAF `chan` HOA tags, OpusHead family, WAV GUIDs from the source's own bytes; write `SA3D` (and `chan`) back into MP4/MOV outputs; list the loss and ask before an MKV output of non-Opus ambisonics; after-check. Fix `is_ambisonic` so AAC+`SA3D` counts. | I + C | M | A wrong result a user would meet today (silent relabel to quad/4.0). Settled by D-046 and D-082. |
| 2 | **IAMF early refusal**: offer MP4 (and raw IAMF) only; refuse MKV/MOV before writing with the reason; Run Log line "Eclipsa Audio (IAMF), N substreams, channel/scene based". | I + C | S | FFmpeg's silent MKV loss; the after-check catches it late. |
| 3 | **Next-generation labels**: MediaInfo-based labels for MPEG-H, AC-4 (+IMS), DTS-UHD, IMAX Enhanced, IAB, binaural, xHE-AAC; DTS-UHD (`dtsx`) refused for remux because FFmpeg cannot name it. | I | S | Cheap, prevents mishandling. |
| 4 | **Production-master protection**: ADM BWF (`axml`/`chna`), Dolby E, IEC 61937: whole-file copy only, refuse trims/conversion. | I | S | Prevents silent destruction of masters. |
| 5 | **Lossless archival inputs**: `.wv` (+`.wvc` check), `.ape`, `.tak`, `.dsf`, `.dff` as inputs; WavPack/TTA copy to MKV; the rest follow decision 2. | I + C (+ D by choice) | S–M | Useful for music libraries; low risk. |
| 6 | **MQA tag notice** | I | S | Small. |
| 7 | **MPEG-H / AC-4 MP4-to-MP4 copy** | C | S each | Only once the owner supplies a real sample; until then refused. |
| 8 | **IAMF decode/encode** | D/E | L | Only per decision 1. |

Each package needs tests on generated files (all of 1, 2, 4 partly, 5 can be generated; section 2 lists what cannot) and an
independent Opus review, as usual. Tracker issues should be opened for each package and for "real samples needed: MPEG-H,
AC-4, DTS-UHD, IAB, Dolby E, ADM BWF Atmos master, MQA, WavPack hybrid, xHE-AAC, DST".

## 6. Settled from existing decisions (not asked)

- Ambisonic marking lost in a copy is **written back** where the output can hold it (D-046); where it cannot (MKV for
  AAC/FLAC/PCM ambisonics), the loss is **listed and needs approval** (D-082 pattern, LossNotice). No down-mix to speakers
  without the user's choice (D-109's "never mix down unless the user chooses").
- Nothing new is ever re-encoded during a trim; new formats join the D-155 refusal list until each is measured.
- MPEG-H decoding via Fraunhofer `mpeghdec` is **not offered**: same FDK licence family that D-117 rules out (FFmpeg itself lists
  `libmpeghdec` as nonfree).
- Production masters (ADM, Dolby E) are protected the way Auro-3D is (D-012/D-069 principle: when unsure, change nothing).

## 7. Owner decisions (two)

### Decision 1. Should the app ever make or play back Eclipsa Audio (IAMF) itself?

**Background.** Eclipsa Audio is Google and Samsung's free immersive sound format (its technical name is IAMF, from the Alliance
for Open Media). A file holds several ordinary sound streams (Opus, AAC, FLAC or uncompressed) plus instructions for mixing them
into any speaker set-up or headphones. The app can already recognise it and copy it unchanged inside MP4 files. Two further
things are possible: **"render"** (turn it into ordinary sound for a given set of speakers, for example to make a FLAC or ALAC
companion copy, D-109) and **"encode"** (create an Eclipsa file from ordinary surround sound). The only free software that does
either, `libiamf` and `iamf-tools`, includes Fraunhofer's FDK AAC code for its AAC streams, which D-117 keeps out of the app.

**Options.**
- **(a) Recognise and copy only (recommended).** Eclipsa files keep working exactly as now; the app cannot make a companion copy
  of an Eclipsa track or create one. Effort small. No licence risk.
- **(b) Add playback-to-speakers for Eclipsa files that use Opus, FLAC or uncompressed streams only**, by building `libiamf`
  without its AAC part (not yet confirmed possible). Users could get a companion copy of most Eclipsa tracks; files using AAC
  would still be refused. Effort large; adds a third-party library to maintain and notarise.
- **(c) Also create Eclipsa files** with `iamf-tools`, again without AAC. Effort large; needs a speaker-layout and mixing design
  of its own; few players exist yet (YouTube, Samsung 2025 TVs, Chrome/Android planned).

**Recommendation: (a) now, and a tracker issue to revisit (b) when FFmpeg gains its own IAMF renderer or libiamf can be built
without FDK.**

### Decision 2. What should happen to sound formats that no output can hold as they are?

**Background.** Some high-resolution and archival formats cannot be copied unchanged into any file the app writes (MKV, MP4,
MOV, WebM, M4A, MP3, Ogg, FLAC): **DSD** (the 1-bit format of Super Audio CDs, in `.dsf` and `.dff` files), **Monkey's Audio**
(`.ape`), **TAK**, **MPEG-4 ALS** and **OptimFROG**. All but OptimFROG can be decoded by FFmpeg. Everything is lossless except
that DSD has to be turned into ordinary multi-bit sound (PCM) at a high rate, which is a change of form many DSD collectors object
to, although nothing audible is lost at 176.4 or 352.8 kHz.

**Options.**
- **(a) Recognise them and refuse with the reason.** Nothing is ever converted; users with these files get no output.
- **(b) Offer an opt-in lossless conversion (recommended):** Monkey's Audio, TAK and ALS become FLAC with identical sound
  (checked by decoding both and comparing); DSD becomes 24-bit FLAC at 176.4 kHz by default (a setting for 88.2 or 352.8 kHz).
  The original is always kept (D-030), the Run Log says "converted", and the result is labelled as made from DSD. Effort medium.
- **(c) Convert automatically** without asking. Faster for users, but changes the format silently, against the owner's principles.

**Recommendation: (b).**

## 8. Still unverified

Everything about MPEG-H, AC-4, DTS-UHD, IAB, Dolby E, ADM BWF Atmos masters, MQA, xHE-AAC decoding, Opus mapping family 3,
WavPack hybrid and DSD WavPack, DST, real APAC/ASAF and real Eclipsa files from YouTube or Samsung; whether a trimmed IAMF file
plays correctly (groups survive, playback not checked); whether players honour a written-back `SA3D` (YouTube is the main
consumer); whether `libiamf` can be built without fdk-aac-free; MQA detection by tags covering all files; FFmpeg 7.1's USAC
decoder claim (from memory, not re-read in the changelog). The FFmpeg 9.0/9.1 changelog itself was not read directly (search
found only third-party summaries).

## Sources

- Google Open Source blog, "Introducing Eclipsa Audio" (15 Jan 2025): https://opensource.googleblog.com/2025/01/introducing-eclipsa-audio-immersive-audio-for-everyone.html
- iamf-tools README and `MODULE.bazel` (BSD-3-Clause-Clear; depends on `fdk_aac`, opus 1.6.1, flac 1.5.0): https://github.com/AOMediaCodec/iamf-tools
- libiamf README and `code/README.md` (decoder only, BSD-3-Clause-Clear, PATENTS file, builds opus, fdk-aac-free, flac; binaural output): https://github.com/AOMediaCodec/libiamf
- AOM licences (BSD-3-Clause-Clear + AOM Patent License 1.0): https://aomedia.org/license/
- FFmpeg `configure` (libmpeghdec, libfdk_aac in `EXTERNAL_LIBRARY_NONFREE_LIST`; liblc3; native `iamf` subsystem): https://raw.githubusercontent.com/FFmpeg/FFmpeg/master/configure
- Fraunhofer mpeghdec (FDK licence): https://github.com/Fraunhofer-IIS/mpeghdec
- Ittiam libmpegh (BSD-3-Clause-Clear, LC profile): https://github.com/ittiam-systems/libmpegh
- MediaInfo change log (IAMF, DTS-UHD, AC-4, IAB entries): https://mediaarea.net/MediaInfo/ChangeLog
- FFmpeg 9.0 release coverage: https://phoronix.com/news/FFmpeg-9.0-Released, https://ubuntuhandbook.org/index.php/2026/09/ffmpeg-9-0-2-released-with-a-large-amount-of-fixes-improvements/
