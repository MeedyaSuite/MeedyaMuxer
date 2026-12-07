Status: Study done 6 Dec 2026; point-in-time, not maintained; decisions in D-226..D-229 and issues #335-#346, #350

# Converting existing spatial audio to IAMF (Eclipsa Audio): feasibility study

Research and planning only, 6 December 2026, one pass, Opus. No repository was changed. It builds on
`/private/tmp/claude-501/s/905453578315/scratchpad/specialist-audio-formats.md` (called "the survey" below) and its files in
`audiofmt/`. Those measurements were reused, not repeated. New test files are in
`/private/tmp/claude-501/s/905453578315/scratchpad/audiofmt/iamf2/` and the scripts that made them are in
`/private/tmp/claude-501/s/905453578315/scratchpad/iamfscripts/`. An AAC-free libiamf build is in
`/private/tmp/claude-501/s/905453578315/scratchpad/build-libiamf/` and the downloaded READMEs and build files are in
`/private/tmp/claude-501/s/905453578315/scratchpad/iamfsrc/`.

Decisions read (read-only, from the `MacRemuxHelper-apac` checkout): D-117 (no FDK AAC), D-046 (write lost details back),
D-082 (refuse what would be lost without saying), and also D-030 (the original is always kept), D-032 (keep recording details
or ask), D-109 (companion copies keep the speakers; never mix down unless the user chooses), D-012/D-069 (protect Auro-3D).
Also read: issue #345 (the owner wants the app to CREATE Eclipsa Audio files).

**Terms used throughout.**
- **IAMF**: the open file format from the Alliance for Open Media (AOM). **Eclipsa Audio** is the consumer brand that Google and
  Samsung put on it.
- **Substream**: one ordinary compressed or uncompressed sound stream inside an IAMF file. It is always mono or stereo, and it
  is coded as Opus, AAC-LC, FLAC or plain PCM.
- **Bed**: a fixed set of speaker channels, for example 7.1 or 7.1.4. The last number counts height speakers.
- **Object**: one sound that comes with its position in the room, which can move over time.
- **Ambisonics** (also called a "scene"): a description of the whole sound field around the listener, independent of speakers.
  Its "order" sets the detail: first order is 4 channels, third order is 16, fourth order is 25.
- **Render**: turn beds, objects or a scene into the signals for one particular set of speakers or for headphones.
- **Lossless**: every sample comes back exactly as it went in.

## 1. The short answer

- **Yes for ambisonics and for ordinary multichannel sound, and the conversion can be exact.** This pass made IAMF files with
  FFmpeg 9.1 and decoded them with the AOM reference decoder (libiamf), built **without any AAC or FDK code**. Every channel came
  back bit for bit:
  - 5.1 and 7.1.4 in 24-bit PCM;
  - first- and third-order ambisonics in 24-bit PCM.

  The decoder also rendered the third-order scene to stereo, 7.1.4 and headphones. This is stage 0 of the plan. It is lawful,
  it needs no licensed decoder, and nothing in it conflicts with D-117.
- **Dolby Atmos, DTS:X and Auro-3D: only their speaker bed can be converted lawfully.** The heights and moving objects are coded
  in proprietary extensions. No decoder that MeedyaSuite may ship can read them. FFmpeg's own source code confirms that it
  decodes only the 7.1 part of TrueHD Atmos and the 5.1 core of E-AC-3 Atmos, and only the DTS-HD MA bed of DTS:X. Open decoders
  for the objects exist (`truehdd`, `harletty`), but they are reverse-engineered and carry no patent licence from Dolby, DTS or
  Auro, so they are not shipped. The result is therefore **approximate**: a 7.1 (or 5.1) IAMF file, labelled as such.
- **MPEG-H 3D Audio (including Sony 360 Reality Audio), Dolby AC-4, DTS-UHD (DTS:X Profile 2) and IAB: not possible.** No
  decoder may be shipped without a paid patent licence (MPEG-H: the Via LA pool), and for the others no open decoder exists.
- **IAMF itself is now large enough for the job.** Version 2.0 (final deliverable, approved 24 August 2026) adds real **objects**
  with positions, a defined renderer (the Open Audio Renderer, OAR) and layouts up to 22.2 (`10.2.9.3`). So an Atmos-like source
  could one day be carried as objects. The limits are the source decoders, the profile limit of 28 channels, and the fact that
  players supporting version 2.0 are not yet known.

## 2. What was measured in this pass (new)

| Test | Result |
|---|---|
| Build libiamf (HEAD `67eaf12`, 3 Nov 2026, IAMF v2.0.0 decoder) with `-DENABLE_BUILD_CODECS=OFF`, giving it only Homebrew libopus and libFLAC | **Builds and runs.** CMake reports "The aac library was not found"; `CONFIG_AAC_CODEC` is not defined. The AAC source files compile to empty objects (only the AAC config parser remains). The decoder announces `codec capability: iamf.005.005.ipcm;iamf.005.005.Opus;iamf.005.005.fLaC` (no `mp4a`). This answers the survey's open question: **libiamf can be built without fdk-aac-free.** |
| FLAC stereo IAMF from the survey (`t/sf.iamf`) decoded by that libiamf | Identical (MD5) to FFmpeg's own decode of the FLAC substream. The stereo-to-stereo path changes nothing. |
| 5.1, 24-bit PCM substreams, FFmpeg 9.1 writer → libiamf to 5.1 (`-d 24 -disable_limiter`) | **Bit-exact, every channel** (`x_pcm24.iamf`). |
| 7.1.4, 24-bit PCM, 7 substreams → libiamf to 7.1.4 | **Bit-exact, every channel.** The decoder's channel order is the IAMF order (sides before backs). FFmpeg's order is backs before sides, so the app must map the channels (`p714.iamf`). |
| First- and third-order ambisonics (4 and 16 mono PCM substreams, scene-based) | Substreams bit-exact against the source. libiamf renders to stereo, 7.1.4 and binaural (`h1.iamf`, `h3.iamf`). FFmpeg needs `audio_element_type=scene`, otherwise it refuses with "Unsupported channel layout". |
| Fourth-order ambisonics (25 channels) through FFmpeg | **FFmpeg writes it but labels it "Simple profile"**, which allows at most 16 channels. MediaInfo shows "Simple Profile". libiamf rejects it ("Invalid channels 25 ... should less than 16"). FFmpeg's writer only ever writes profile 0 or 1 (`iamf_writer.c`: `primary_profile = nb_audio_elements > 1`). **Above 16 channels, the FFmpeg route makes non-conforming files.** |
| Opus 7.1.4 (FFmpeg libopus; mono C and LFE need `aformat=channel_layouts=mono`) | Writes and decodes (`o714.iamf`, 266 kB for 2 s). |
| FLAC 16-bit 5.1, and FLAC 16-bit third order | Decode correctly. |
| **FLAC 24-bit (5.1 and 7.1.4, raw and MP4)** | **libiamf crashes (segfault, exit 139).** The cause is not known: it could be a libiamf fault, Homebrew's FLAC 1.5.0 instead of the pinned 1.4.2, or something in FFmpeg's FLAC configuration. Until it is solved, 24-bit lossless output uses PCM. |
| Loudness | FFmpeg writes **0 LKFS placeholders** unless it is given values. The app measured them by rendering with libiamf and running FFmpeg `ebur128`: stereo −8.2 LUFS, 5.1 −6.5 LUFS. These values can be passed to FFmpeg's `integrated_loudness`, `digital_peak` and `true_peak` layout keys. |
| libiamf exit codes | **It exits 0 even when it refuses a file**, leaving a 44-byte WAV with no sound. Verification must check the number of decoded samples, never just the exit code. |
| iamf-tools build files (`CMakeLists.txt`, `MODULE.bazel`, `build_cmake.sh`) | **FDK AAC is always compiled** (`fdk_aac_static` is linked unconditionally; Bazel pulls Android `external/aac`). There is no switch to turn it off. It cannot ship under D-117 without our own patch. |

## 3. Each source format: what it carries, the lawful route, and the verdict

"Faithful" means every channel, position or scene detail survives (exactly, if the substreams are lossless). "Approximate" means
something audible is lost and must be declared. "Impossible" means there is no lawful decoder we could ship.

| Source | What it carries | Lawful, technical route to decode | Verdict for IAMF |
|---|---|---|---|
| **Ambisonics**: AmbiX WAV/CAF/MOV, MP4/MOV with `SA3D`, Opus mapping family 2 (orders 1–3), FuMa `.amb` | A sound-field scene (ACN/SN3D order for AmbiX; FuMa uses a different order and scaling up to third order) | FFmpeg decodes PCM, FLAC, AAC and Opus. FuMa to AmbiX is a fixed reorder and rescale (exact for PCM). Detection of the marking is survey package 1. | **Faithful**: IAMF scene-based uses AmbiX itself. Lossless with PCM (measured) or FLAC 16-bit. Up to third order (16 channels) in the Simple profile today. Fourth order (25 channels) needs the Base-Enhanced profile, which FFmpeg cannot write (stage 2). OAR renders up to fourth order; the specification allows up to 14th order. An Opus family 2 source could in principle be moved into IAMF Opus substreams without re-encoding (both use RFC 8486 mapping family 2). **Not verified**; until then it is decoded and re-encoded (lossy to lossy) or stored as FLAC/PCM. |
| **Plain multichannel PCM / FLAC / ALAC / WavPack** (stereo, 5.1, 7.1, 5.1.2, 5.1.4, 7.1.2, 7.1.4, 9.1.6, 3.1.2) | A bed | FFmpeg | **Faithful, lossless** (measured for 5.1 and 7.1.4). Layouts that IAMF does not name (6.1, 7.1 "wide" with front-centre pairs, 22.2 before v2.0) need a stated choice: map to the nearest IAMF layout (approximate) or refuse. 22.2 has a named layout in v2.0 (`10.2.9.3`), which needs our own writer (stage 2). |
| **Lossy surround**: AC-3, E-AC-3 without Atmos, AAC 5.1/7.1, DTS core, Opus multichannel | A bed | FFmpeg's native decoders (no extra licence needed to decode; patents on AC-3 and DTS core have expired; E-AC-3 and AAC decoding are already part of FFmpeg and of macOS) | **Faithful to the decoded sound** if stored as FLAC/PCM. Re-encoding to Opus adds a second loss ("approximate, small loss"). |
| **Dolby Atmos in TrueHD** (Blu-ray) | A 2-, 6- and 8-channel presentation in substreams 0–2, plus a 16-element spatial presentation (objects and bed) in substream 3 | FFmpeg `mlpdec.c`: "limit to decoding 3 substreams, as the 4th is used by Dolby Atmos". It decodes the **lossless 7.1** that the Dolby encoder made from the Atmos mix. Objects: only Dolby-licensed renderers (Dolby's own tools, licensed devices). `truehdd` (Apache-2.0) and `harletty` (Apache-2.0 with GPL/LGPL parts) decode the objects by reverse engineering. **No Dolby patent licence, so not shipped.** | **Approximate**: an exact copy of the 7.1 presentation; heights and object movement are lost. |
| **Dolby Atmos in E-AC-3 JOC** (streaming) | A lossy 5.1 core plus JOC object data (typically 12–16 elements) | FFmpeg decodes the **5.1 core only** (it only flags the profile, `AV_PROFILE_EAC3_DDP_ATMOS`). Apple's frameworks play Atmos through AVPlayer. Whether AudioToolbox will hand a 7.1.4 render to an app, and whether Dolby's terms allow that render to be saved, are **not confirmed**. Apple developer forum posts suggest only AVPlayer outputs Atmos. | **Approximate**: 5.1, lossy source. |
| **DTS:X** (DTS-HD MA + X) | A lossless bed (often 7.1) plus object extension data | FFmpeg decodes the MA bed (it names the profile "DTS-HD MA + DTS:X"). Objects: DTS-licensed decoders only. `harletty` claims an unlicensed decode; not shipped. | **Approximate**: exact bed, objects lost. |
| **DTS:X Profile 2 / DTS-UHD** | Objects and bed (streaming, IMAX Enhanced) | None: FFmpeg has no codec ID (survey) | **Impossible.** |
| **Auro-3D** | Channel-based heights (up to 13.1) hidden by Auro-Codec in the low bits of 24-bit PCM 5.1/7.1 | No open, licensed Auro decoder. `harletty` claims a reverse-engineered one; not shipped. | **Impossible for the heights.** The base 5.1/7.1 could be copied bit for bit into 24-bit PCM substreams, but no IAMF player would decode the hidden heights, and any mixing gain destroys them. D-012/D-069 protect such tracks. **Refuse, with the reason.** |
| **MPEG-H 3D Audio / Sony 360 Reality Audio** | Objects, bed and higher-order ambisonics. 360RA delivery levels differ by object count (exact numbers not confirmed). | Fraunhofer `mpeghdec` (FDK-type licence, no patent grant; FFmpeg lists it as nonfree). Ittiam `libmpegh` (BSD-3-Clause-Clear) but its patents are pooled by Via LA (decoder royalty from US$0.70 per unit). | **Impossible without a paid patent licence.** |
| **Dolby AC-4 (including IMS), IAB** | Objects and bed | No open decoder | **Impossible.** |
| **Apple APAC** (Apple Spatial Audio) | Bed, objects and higher-order ambisonics | AudioToolbox decodes APAC on macOS (survey). **Not tested** which layout or scene it outputs. | Possibly **approximate** via AudioToolbox; unverified, later stage. |
| **ADM BWF master** (Dolby Atmos ADM, EBU ADM) | Bed, objects with positions, and scenes, as plain PCM plus XML | Readable without any licence (open ITU-R BS.2076 metadata). iamf-tools' ADM converter currently folds objects into **third-order ambisonics** ("objects not directly representable", experimental). | **Approximate today** (objects panned into a bed or scene). **Potentially close to faithful** with IAMF 2.0 objects, up to the profile's 28 channels. Real Atmos masters hold up to 118 objects, so they would still need clustering. This is the only lawful way to get real Atmos positions in: the user exports ADM from their own licensed Dolby tools. |
| **Binaural stereo** | Two ears | Any decoder | **Faithful** (IAMF has a "Binaural" layout label). |

## 4. What IAMF can express (verified against the specification)

From the IAMF v2.0.0 specification (final deliverable dated 10 August 2026; libiamf states approval on 24 August 2026), the
v1.1.0 specification and the OAR v1.0.0 specification (27 May 2026):

- **Codecs for substreams:** Opus, AAC-LC (`mp4a`), FLAC and LPCM (`ipcm`). Every substream is mono or stereo.
- **Channel layouts:** Mono, Stereo, 5.1, 5.1.2, 5.1.4, 7.1, 7.1.2, 7.1.4, 3.1.2 and Binaural. The "expanded" layouts add
  9.1.6, LFE, several stereo pairs, Top-4/Top-6, 3.0, and in v2.0 also 10.2.9.3 (22.2), LFE-Pair, Bottom-3/4, 7.1.5.4, Top-1
  and Top-5.
- **Scalable channel audio:** layers such as stereo → 5.1 → 7.1.4, with demixing and "recon gain" parameters, so that a small
  player can use only the first layer.
- **Ambisonics (scene-based):** AmbiX (ACN order, SN3D scaling), mode MONO (one mono substream per channel; required for PCM)
  or PROJECTION (a demixing matrix). The channel count is (n+1)² for n = 0 to 14, so up to 14th order; the profiles cap the
  total.
- **Objects (new in v2.0):** an object-based audio element holds **1 or 2 objects** (mono or stereo coded). Positions are
  polar or Cartesian (8- or 16-bit), and parameter blocks can animate them (step, linear, Bézier).
- **Profiles:**

  | Profile | Audio elements | Channels | Notes |
  |---|---|---|---|
  | Simple | 1 | 16 | |
  | Base | 2 | 18 | |
  | Base-Enhanced (v1.1) | up to 28 | 28 | e.g. third order + 7.1.4 |
  | Base-Advanced (v2.0) | up to 18 | 18 | must handle objects; two codecs, one of them LPCM |
  | Advanced-1 (v2.0) | up to 18 | 18 | channels, scenes and objects in any mix |
  | Advanced-2 (v2.0) | up to 28 | 28 | |

  The Simple and Base limits are taken from the v1.0 errata cited by the v1.1 text and were not re-read word for word.
- **Mix presentations:** each one names the elements, their gains and their rendering settings (headphones mode: world-locked,
  head-locked; binaural filter profile). It **must carry loudness for stereo**. Loudness information is measured to ITU-R
  BS.1770-4: integrated loudness, digital peak, optional true peak, dialogue/album anchored loudness, and in v2.0 momentary
  loudness and loudness range. Several mix presentations are allowed (for example an immersive mix and a dialogue-boosted mix).
- **Rendering:** v2.0 makes the **OAR default renderer normative** where no preferred renderer is signalled. Its reference code
  (`AOMediaCodec/oar`, BSD-3-Clause-Clear plus the AOM patent licence) renders channel beds, ambisonics up to fourth order and
  objects, to speakers or to headphones (the Open Binaural Renderer). libiamf includes it.
- **Containers:** raw `.iamf` and MP4 (`iamf` sample entry, `iamf` brand). The survey measured that MKV silently drops IAMF and
  MOV refuses it, so the output is MP4 or `.iamf` only.

**What this means for fidelity.** Beds and scenes map one to one. Objects map one to one only where the source decoder gives
positions (ADM masters; not Atmos/DTS:X bitstreams), and only up to 28 channels in total. **Player support for v2.0 objects is
unknown.** Samsung's 2025 TVs and YouTube launched on v1.x; that they accept v2.0 is not confirmed. A "faithful" v2.0 file may
therefore play badly or not at all on today's devices, so v1.x channel and scene output is the safe default.

## 5. What a conversion tool needs

**Encoders for the substreams.** Use FLAC (16-bit; 24-bit waits on the crash in section 2), LPCM (24-bit, exact, large) and
Opus (libopus, small, the format YouTube and Samsung use). **No AAC substreams.** FDK is ruled out by D-117. Apple's AAC encoder
could technically make AAC-LC substreams, but nothing needs them, and the AAC-free verifier could not check them.

**Writing the IAMF descriptors and frames.** There are three candidates:

| Writer | Fit | Limits |
|---|---|---|
| **FFmpeg 9.1 native IAMF muxer** (LGPL; `-stream_group`) | Measured working for channel-based (stereo, 5.1, 7.1.4) and scene-based (orders 1 and 3), raw and MP4; it supports expanded layouts in code | Profile always 0 or 1, so **no more than 16 channels**. No objects. Loudness must be supplied by us. Option syntax is fragile (`audio_element_type=scene`, `parameter_rate` on every parameter). External FFmpeg must have libopus for Opus (Homebrew 9.1 has it); the app's bundled `ffmpeg-fdk` must not be used for this. |
| **iamf-tools encoder** (BSD-3-Clause-Clear + AOM patents) | Complete encoder, all profiles, loudness calculator, ADM input; Google's own Eclipsa Studio uses it | **Always compiles FDK AAC**, so it cannot ship without our own patch that removes `aac_encoder`/`aac_decoder`. Bazel build; heavy (protobuf, Abseil). Fine as a **developer-machine reference** to cross-check our files (D-117 does not rule out local use). |
| **Our own OBU writer** (in Python for MeedyaMuxer, or Rust in MeedyaSuite-core for all apps) | Full control: Base-Enhanced, several mix presentations, v2.0 layouts and objects later | Largest effort. Needs conformance tests against libiamf and AOM's test vectors (in the libiamf repository). |

**Verification.** Ship the **AAC-free libiamf decoder** (with OAR) as a small signed helper, or use it in tests only. For every
output:
1. Decode the file to each layout in its mix presentation.
2. Check that the decoded length equals the source length (never trust the exit code).
3. For lossless output, compare every channel bit for bit with the source (as done in section 2; mind the channel-order mapping).
4. For Opus output, check level and correlation per channel against the source within stated limits.

Loudness is measured on libiamf's own (OAR) render with `ebur128` and written into the mix presentation. Cross-check with
iamf-tools and MediaInfo on a developer machine. Playback on a real Samsung TV, YouTube, Chrome or Android stays **unverified**
until someone tries it.

## 6. Licences and patents

| Component | Licence | Patents | May an open-source or proprietary notarised macOS app ship it? |
|---|---|---|---|
| IAMF specification, OAR specification | AOM | AOM Patent License 1.0: royalty-free; ends for a licensee who sues over IAMF patents | Yes |
| libiamf (decoder) + OAR + OBR | BSD-3-Clause-Clear | AOM Patent License 1.0 | **Yes, built AAC-free** (measured). Its build fetches Abseil (Apache-2.0), Eigen (mainly MPL-2.0, with some LGPL parts unless `EIGEN_MPL2_ONLY`; which parts OAR uses was not checked) and pffft (FFTPACK BSD-style). Test-only: googletest. |
| fdk-aac-free (libiamf's default AAC) | Fraunhofer FDK licence | No patent grant | **No** (D-117). Excluded by `ENABLE_BUILD_CODECS=OFF`. |
| iamf-tools | BSD-3-Clause-Clear | AOM | Only with FDK patched out. Otherwise developer-machine use only. |
| libopus | BSD-3-Clause | Royalty-free grants from the contributors | Yes |
| libFLAC / libogg | BSD-3-Clause | None known | Yes |
| FFmpeg | LGPL-2.1+ for our own build; the Homebrew build is GPL but is installed by the user and called as a separate program | The IAMF muxer has no patent burden | Yes, as now |
| `roar` (Rust port of OAR, AOM) | BSD-style (AOM copyright 2026) + PATENTS | AOM | Yes; useful if the writer lives in MeedyaSuite-core (Rust) |
| `truehdd`, `harletty`, Cavern | Apache-2.0 / GPL parts / custom | **No licence for Dolby, DTS or Auro patents** | **No** (owner's lawfulness principle) |
| Fraunhofer `mpeghdec`, Ittiam `libmpegh` | FDK-type / BSD-3-Clause-Clear | MPEG-H pool at Via LA, per-unit royalty | **No** (needs a paid licence) |
| The name **"Eclipsa Audio"** | Brand of Google and Samsung; certification run by HDR10+ Technologies | — | The format is free to use. The **name** is reportedly for approved, certified products (LG supports IAMF without using the name). **Settled below:** the app calls its output "IAMF" and mentions Eclipsa Audio only to describe the format. |

Notarisation: libiamf, OAR, libopus and libFLAC are plain C/C++ with no JIT. They build as static libraries for arm64/x86_64 and
sign with the hardened runtime like the existing helpers. For MeedyaConverter's App Store build, an in-process library or an
embedded, signed helper works inside the sandbox.

## 7. The honest quality statement, and the safety rules

Shown **before** the job runs (with the option to cancel), repeated in the Run Log, and written as the new track's title or
comment. Wording to use:

- **Exact:** "Converted to IAMF without any change to the sound: every channel was checked after writing and matches the
  original exactly."
- **Small loss (Opus):** "Converted to IAMF using Opus compression at N kbit/s per channel. Like any compressed audio this loses
  some detail; most listeners will not hear it. The original is unchanged."
- **Speaker bed only (Atmos, DTS:X):** "This Dolby Atmos (or DTS:X) track keeps its height speakers and moving sounds in a part
  that no software we are allowed to include can read. The new IAMF file holds only the track's 7.1 (or 5.1) speaker mix: **no
  height sound, and no sounds that move around you.** It is less immersive than the original. The original is unchanged."
- **Cannot convert:** "This track (MPEG-H / 360 Reality Audio / AC-4 / DTS:X Profile 2 / Auro-3D heights) cannot be read by
  any software we are allowed to include, so it cannot be converted. It is copied unchanged where the output allows."

Rules, applied from existing decisions and not asked again:
- **The source is never replaced or changed** (D-030). The IAMF result is a new file or an added track.
- **Conversion is never automatic.** It is an explicit choice per job, with the statement above (D-032 and D-082 pattern).
- **Output only to MP4 or `.iamf`.** MKV and MOV are refused before writing (survey; #336).
- **Every result is verified** by decoding (section 5). If verification fails, the output is removed and the job reports a
  failure, never a silent success.
- **Never mix down without the user's choice** (D-109). A layout IAMF cannot name is refused, or mapped only by an explicit
  choice.
- **Auro-3D and production masters are protected** (D-012/D-069, survey section 4d).

## 8. Staged plan

| Stage | Contents | Size | Tested with generated files | Stays unverified |
|---|---|---|---|---|
| **S0-spec** | One shared specification and a set of test files (section 9) | S | — | — |
| **S0a: plain multichannel → IAMF** | PCM, FLAC, ALAC, WavPack and lossy surround beds (AC-3, E-AC-3 core, AAC, DTS core and MA) in IAMF-named layouts up to 16 channels (stereo through 9.1.6); Simple profile; one mix presentation with measured loudness for stereo and the native layout; substreams FLAC-16, LPCM-24 or Opus; MP4 or `.iamf`; FFmpeg writer; AAC-free libiamf verifier | M | Yes: all layouts can be generated and checked bit for bit | Playback on Samsung, YouTube, Chrome, Android; whether 9.1.6 works through FFmpeg (not measured) |
| **S0b: ambisonics → IAMF** | AmbiX orders 1–3 from WAV, CAF, MOV, `SA3D` MP4, Opus family 2 (decoded), and FuMa (converted); scene-based, MONO mode; depends on the survey's ambisonic-detection package | M | Yes (first and third order measured) | Opus family 2 re-wrap without re-encoding; player behaviour |
| **S1: beds of immersive bitstreams** | TrueHD Atmos 7.1, E-AC-3 JOC 5.1, DTS:X MA bed, behind the "speaker bed only" statement | S–M | Partly: FFmpeg can make TrueHD, E-AC-3 and DTS without Atmos or X; the detection flags come from FFmpeg profiles | Real Atmos and DTS:X samples (the owner supplies them) |
| **S2: own writer** | Base-Enhanced (up to 28 channels: fourth order, third order + 7.1.4); several mix presentations; v2.0 layouts (22.2); 24-bit FLAC once the crash is understood; ADM BWF input (objects rendered to a bed or third order, as iamf-tools does) | L | Yes, against libiamf and the AOM test vectors | Real Atmos ADM masters |
| **S3: IAMF 2.0 objects** | ADM objects as real IAMF objects (Advanced profiles); Apple APAC via AudioToolbox if it measures well | L | Partly | Whether any player plays v2.0; Apple and Dolby terms for rendering E-AC-3 JOC |
| **Not planned** | Decoding Atmos, DTS:X or Auro objects with reverse-engineered decoders; MPEG-H/360RA, AC-4, DTS-UHD, IAB | — | — | Would need a licence change |

An independent Opus review follows each stage, as usual.

## 9. One specification shared by MeedyaMuxer, MeedyaConverter and MeedyaSuite-specs

- `MeedyaSuite/MeedyaSuite-specs` exists but has **no commits yet**. Put the specification there as `iamf-conversion/`:
  - the rules in sections 3, 5 and 7;
  - the layout and channel-order tables;
  - the quality statements, word for word;
  - the generator scripts for the test files, with the expected MD5 of each decoded channel;
  - the pinned libiamf commit and build line.

  Each application's `docs/decisions/` then carries a **pointer** to the specification's commit hash, never a copy.
- **MeedyaConverter is out of step.** `Sources/ConverterEngine/Models/AudioCodec.swift` maps `.iamf` to an FFmpeg encoder called
  `"libiamf"`, which does not exist: libiamf is a decoder only, and FFmpeg's IAMF support is a muxer. `Project_Plan.md` item 7.2
  says "decode, encode ... via libiamf". Both need a MeedyaConverter tracker issue.
- **MeedyaSuite-core** (Rust; `meedya-codecs` already models spatial audio) is the natural long-term home for the stage 2 writer.
  AOM's `roar` (a Rust port of OAR) could sit beside it. Its Swift bindings are still "planned", so stage 0 is faster in
  MeedyaMuxer, which already runs FFmpeg.
- **Proposed new decision file** (application of D-117, so no owner confirmation is needed): "IAMF is created with FFmpeg's
  muxer and checked with libiamf built without AAC. No FDK code ships. iamf-tools is used only on developer machines." Record it
  on #345.

## 10. Owner decisions (three)

### Decision A. Where is the conversion built first?

**Background.** The owner wants conversion "if not in MeedyaMuxer, for wider open support, but also in MeedyaConverter and
other applicable MeedyaSuite applications". The rules can be shared as a written specification plus test files (section 9).
The code itself lives in one of three places:
- **MeedyaMuxer**: Python and Swift; it already drives FFmpeg.
- **MeedyaConverter**: Swift.
- **MeedyaSuite-core**: a shared Rust library; its connection to Swift apps is not built yet.

**Options.**
- **(a) Recommended: MeedyaMuxer first, against the shared specification; MeedyaConverter follows using the same specification
  and test files.** First stage within weeks (stage 0, size M + M). The two apps' code is separate, but the shared tests keep
  them in step.
- (b) Build it once in MeedyaSuite-core and use it from both apps. Less duplicated code later, but it first needs the Rust-to-Swift
  connection (size L) before anyone can use it.
- (c) A separate small open-source command-line tool that both apps call. This is the most "open", but it is a fourth thing to
  build, sign and release.

**Recommendation: (a)**, with stage 2 (our own writer) planned for MeedyaSuite-core.

### Decision B. What sound coding should a new IAMF file use by default?

**Background.** Inside IAMF each speaker pair is stored with one coding:
- **FLAC** (exact, about half the size of plain PCM; 16-bit only for now because of the crash in section 2);
- **plain PCM** (exact, largest; 7.1.4 at 24-bit is about 100 MB per minute);
- **Opus** (much smaller, about 2 MB per minute for 7.1.4; a tiny audible loss at most; the coding YouTube and Samsung devices
  are known to use).

Whether consumer players handle FLAC or PCM inside IAMF is not confirmed.

**Options.**
- **(a) Recommended: follow the source.** An exact source (PCM, FLAC, ALAC, TrueHD, DTS-HD MA) becomes exact IAMF (FLAC for
  16-bit, PCM for 24-bit). A compressed source becomes Opus at a high rate. A setting lets the user always choose Opus, for
  example for sharing.
- (b) Always Opus: small files that are most likely to play everywhere, but exact sources lose a little.
- (c) Always exact (FLAC or PCM): no loss, but very large files that may not play on some devices.

**Recommendation: (a).**

### Decision C. Should Dolby Atmos and DTS:X tracks be offered as "speaker bed only" conversions?

**Background.** The heights and moving sounds of Atmos and DTS:X can only be read by software licensed from Dolby or DTS.
Free decoders made by reverse engineering exist, but shipping them would risk patent claims, so they are not used (the owner's
lawfulness principle). What can be read lawfully is the track's ordinary speaker mix: 7.1 for TrueHD Atmos and DTS:X, exactly;
5.1 for streaming Atmos, already compressed.

**Options.**
- **(a) Recommended: offer it, opt-in, with the plain statement in section 7.** The file is named and labelled as made from the
  speaker mix (for example "7.1 from Dolby Atmos"). Users get a working IAMF file, and nobody is misled.
- (b) Refuse these tracks entirely and convert only true ambisonic or channel sources. Simpler and never disappointing, but users
  with only Atmos discs get nothing.
- (c) Later, also accept an ADM master the user exported with their own licensed Dolby tools (stage 2/3). This is the only lawful
  way to bring real Atmos positions into IAMF. It can be added on top of (a) or (b).

**Recommendation: (a) now; (c) as a tracker issue for stage 2.**

## 11. Settled from the owner's principles (listed, not asked)

- Nothing replaces or alters the source; conversion is opt-in per job and always verified (D-030, D-032, D-082).
- No FDK code ships. libiamf is built AAC-free; iamf-tools is used on developer machines only (D-117).
- No reverse-engineered Dolby, DTS or Auro decoders; no MPEG-H decoder without a licence (lawfulness).
- **Profile default.** The default output is the most widely playable IAMF: v1.x Simple profile, channel or scene, at most 16
  channels. Higher profiles, v2.0 layouts and objects become settings once built (safe default + setting).
- **Naming.** The interface names the output "IAMF". The help says it is "the open format used by Eclipsa Audio". No logo, and no
  claim of certification.
- Auro-3D tracks are refused for IAMF conversion (D-012/D-069).
- Layouts IAMF cannot name are refused unless the user picks a mapping (D-109).

## 12. Still unverified, and tracker issues to open

- libiamf crash on 24-bit FLAC substreams: find the cause (FLAC 1.4.2 vs 1.5.0, libiamf, or FFmpeg) and report it upstream.
- 9.1.6 and other expanded layouts through FFmpeg's writer: not measured.
- Re-wrapping Opus family 2 into IAMF Opus substreams without re-encoding.
- Player support (Samsung 2025 TVs, YouTube upload, Chrome, Android) for FLAC/PCM substreams and for v2.0 objects.
- Apple: whether AudioToolbox renders E-AC-3 JOC or APAC to multichannel for an app, and the terms for saving that render.
- 360RA object counts per level; MPEG-H licence terms: noted, not needed.
- Real Atmos, DTS:X and ADM samples from the owner, for stage 1 and stage 2.
- MeedyaConverter: correct the wrong "libiamf encoder" mapping and Project_Plan item 7.2.
- Eigen's LGPL parts inside OAR (check before shipping libiamf).

## Sources

- IAMF v2.0.0 specification: https://aomediacodec.github.io/iamf/ ; v1.1.0: https://aomediacodec.github.io/iamf/v1.1.0.html
- OAR v1.0.0 specification: https://aomedia.org/specifications/oar/1.0.0/ ; OAR press release (30 July 2026): https://aomedia.org/press%20releases/AOMedia-Publishes-Open-Audio-Renderer_OAR_v1-Advancing-Open-Spatial-Audio/
- IAMF 2.0 coverage: https://linuxiac.com/?p=223838 , https://pbxscience.com/?p=26110
- libiamf (README, `code/CMakeLists.txt`, `code/README.md`, PATENTS): https://github.com/AOMediaCodec/libiamf (built at `67eaf127`)
- OAR reference code: https://github.com/AOMediaCodec/oar (submodule `a7a5cc89`); roar: https://github.com/AOMediaCodec/roar
- iamf-tools (README, `CMakeLists.txt`, `MODULE.bazel`, `build_cmake.sh`, `docs/iamf_encoder_main.md`, `iamf/cli/adm_to_user_metadata/README.md`, LICENSE, PATENTS): https://github.com/AOMediaCodec/iamf-tools
- AOM licences: https://aomedia.org/license/ , https://aomedia.org/license/patent-license/
- Eclipsa Studio: https://github.com/google/eclipsa-studio ; Eclipsa Audio plugin: https://github.com/google/eclipsa-audio-plugin
- Eclipsa launch: https://opensource.googleblog.com/2025/01/introducing-eclipsa-audio-immersive-audio-for-everyone.html ; Samsung: https://news.samsung.com/global/samsung-brings-eclipsa-audio-3d-technology-developed-with-google-to-2025-tvs-and-soundbars ; certification: https://www.cepro.com/news/hdr10-technologies-launches-eclipsa-audio-certification-program/623114 ; brand use: https://www.techradar.com/televisions/lg-clarifies-that-the-new-dolby-atmos-rival-eclipsa-audio-should-work-on-its-tvs-but-lg-is-not-supporting-eclipsa-audio-got-that
- FFmpeg source: `libavformat/iamf_writer.c`, `libavcodec/mlpdec.c`, `libavcodec/ac3dec.c`, `libavcodec/profiles.c` at https://github.com/FFmpeg/FFmpeg ; FFmpeg 9.1 man page (`-stream_group`)
- Reverse-engineered decoders (not used): https://github.com/truehdd/truehdd , https://github.com/harletty/harletty-bridge
- MPEG-H pool: https://www.via-la.com/licensing-2/mpeg-h/mpeg-h-3d-audio-license-fees ; Sony 360RA licensing: https://www.sony.net/Products/360RA/licensing
- Apple forum reports (Atmos output only through AVPlayer; unconfirmed): https://developer.apple.com/forums/thread/750372
