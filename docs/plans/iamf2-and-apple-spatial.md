Status: Study done 6 Dec 2026; point-in-time, not maintained; decisions in D-226..D-229 and issues #335-#346, #350

# IAMF 2.0, and converting Apple Spatial Audio to IAMF (Eclipsa Audio)

Research and planning only. Written 6 December 2026 in one pass, on Opus. No repository was changed and nothing was committed.
This report extends `/private/tmp/claude-501/s/905453578315/scratchpad/spatial-to-iamf-feasibility.md` (called "the first
study" below) and does not repeat it. New test files are in `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2test/` and
`/private/tmp/claude-501/s/905453578315/scratchpad/apactest/`. The scripts that made them are in
`/private/tmp/claude-501/s/905453578315/scratchpad/iamf2scripts/`. Older reference decoders, built without AAC, are in
`/private/tmp/claude-501/s/905453578315/scratchpad/libiamf-old/`.

Owner requests covered: the 6 December request ("include IAMF 2.0 ... option for use if it doesn't offer native backward
compat with v1 ... Apple Spatial Audio to Eclipsa ... list of desirables for MeedyaMuxer, MeedyaConverter and other MeedyaSuite
applications"), and the follow-up decision on the same day: if IAMF 2.0 is natively backward compatible, MeedyaMuxer should
support it now where possible. That means 2.0 is the default for new files where it is compatible, and a setting writes
version 1 only.

**Terms.**
- **IAMF** is the open audio file format from the Alliance for Open Media (AOM). **Eclipsa Audio** is the brand Google and
  Samsung use for it.
- A **decoder** (or player) reads the file and produces sound.
- A **v1 player** is one built for IAMF 1.0 or 1.1. A **v2 player** is built for IAMF 2.0.
- A **profile** is a named feature level, such as Simple, Base, Base-Enhanced or Advanced-1. A player supports some profiles
  and not others.
- An **audio element** is one sound part of the file: a speaker bed, a sound-field, or an object.
  - A **bed** is fixed speaker channels, for example 7.1.4.
  - A **sound-field** is ambisonics, a speaker-independent description of all the sound around the listener. Its "order" sets
    the detail: first order is 4 channels, third order is 16, fifth order is 36.
  - An **object** is one sound with a position.
- A **mix presentation** is a recipe that says which audio elements to play together and at what level. A file may hold
  several, and the player picks one.
- A **fallback mix** is an extra mix presentation that uses only version 1 features, so that older players have something
  to play.
- **Render** means turning beds, sound-fields or objects into the signals for particular speakers or for headphones.
- **APAC** is Apple's audio codec for spatial sound. **ASAF** is Apple's production format, the master file a studio works
  on before encoding.
- **AudioToolbox** is the part of macOS that encodes and decodes audio.

---

## 1. Short answers

1. **Is IAMF 2.0 natively backward compatible with version 1? Yes, by design, but only when the file is written for it, and
   not with every player.**
   - **The mechanism.** Since version 1.0 the specification has let a file declare two profiles. The *primary* profile is
     the old one a player needs. The *additional* profile is the new one. Version 1 players are told to skip audio elements
     and mix presentations they do not understand.
   - **Measured.** I made an IAMF 2.0 file (a stereo bed plus four positioned objects) that also carries a version 1
     fallback mix. AOM's own **version 1.0.1 and 1.1.0 reference decoders played the fallback**. The current 2.0 decoder
     played the full object mix. The same 2.0 file without the fallback gave the old decoders **silence**.
   - **But FFmpeg 9.1 refuses the whole file** ("Invalid data found when processing input"). This covers both the plain 2.0
     file and the one with a fallback. Players built on FFmpeg will therefore not open it, and nor can MeedyaMuxer's own
     FFmpeg-based reading.
   - **Untested:** Samsung TVs, Android and Chrome.
2. **Can we write 2.0 today with tools we may ship? Not with FFmpeg.**
   - FFmpeg 9.1 writes only the Simple and Base profiles of version 1.
   - AOM's encoder, iamf-tools (version 3.0.0 or later), writes 2.0, but it always includes the FDK AAC code that D-117 rules
     out. It is therefore for developer machines only.
   - 2.0 output therefore needs our own small writer. A working start already exists as a test tool: it rewrote a 2.0 file's
     profile fields and added a fallback mix that both decoder generations accepted.
3. **For everything the first stage converts, version 1 already is 2.0.** Beds up to 9.1.6 and sound-fields up to third
   order:
   - are written in version 1 profiles;
   - remain valid IAMF 2.0 (2.0 keeps those profiles);
   - played on both decoder generations (measured).

   2.0 adds something only for **objects** (from ADM master files), **22.2 beds** (Japanese broadcast) and more than 28
   channels.
4. **Apple Spatial Audio to IAMF: yes for most of what an ordinary user has, approximately for Apple's object-based content,
   and never for copy-protected content.**
   - **iPhone spatial recordings** are first-order sound-fields coded in APAC. **Apple Immersive Video** is fifth order plus
     15 objects (Apple's own figures).
   - On this Mac, AudioToolbox:
     - encoded and decoded APAC sound-fields of orders 1 to 3 and beds from stereo to 9.1.6, with the layout labelled
       correctly;
     - refused fourth order, and refused 7.1.4 plus third order in one track;
     - stored channels labelled as objects as **plain unlabelled channels**. The public interface therefore has no way in
       for objects.
   - Decoded APAC went into IAMF **bit for bit** (7.1.4 and third order, measured).
   - AudioToolbox will also **render** a third-order APAC sound-field to 7.1.4 speakers (measured). This is the route for
     content whose objects cannot be carried.
   - Apple Music's Dolby Atmos is copy-protected (FairPlay), so it is refused.

---

## 2. What was measured in this pass

| Test | Result |
|---|---|
| Built AOM's **libiamf v1.0.1** (`b107327`) and **v1.1.0** (`f06e919`) decoders without AAC (Homebrew libopus and libFLAC) | Both build and run. With the v2.0 build from the first study (`67eaf12`), that gives three decoder generations for tests. |
| AOM test vector `test_000118` (primary Simple, additional Base: the version 1 form of the same mechanism) | All three decoders play it (960,044-byte WAV). |
| AOM 2.0 vectors `test_000901` (stereo bed + 4 objects, Advanced-1) and `test_001002` (22.2 bed + objects, Advanced-2) | v1.0.1 and v1.1.0: **silence** (44-byte WAV, exit code 0). v2.0: plays. The v2.0 output of 000901 matches AOM's reference render to within 1 sample step. |
| **Backward-compatible 2.0 file** (`iamf2test/compat_s4.iamf`): 000901 with the profile fields set to primary Simple, additional Advanced-1, plus a new fallback mix (id 43) holding only the stereo bed | v1.0.1 and v1.1.0 **play mix 43**. Their output is identical (MD5) to the v2.0 decoder told to play mix 43. Extra file size: 82 bytes. The same with primary Base also plays. |
| Same file with primary **Base-Enhanced** (a version 1.1 profile) | v1.1.0 plays it; **v1.0.1 gives silence**. The primary profile must therefore be the lowest one the fallback needs (Simple or Base). |
| Which mix the v2.0 decoder picks in `compat_s4.iamf` | 7.1.4, 5.1 and headphones: the full object mix (42). **Stereo speakers: the fallback (43)**, because the specification's selection rule prefers a mix that is a single stereo element on stereo speakers. A lone-stereo fallback therefore takes over from the object mix on stereo speakers in 2.0 players. |
| **FFmpeg 9.1** on 000901 and on `compat_s4.iamf` | **Both refused.** FFmpeg skips the object element ("Unknown audio_element_type ... Ignoring"), then fails the mix that names it ("Invalid Audio Element with id 301 referenced by Mix Parameters 42"). The source (`libavformat/iamf_parse.c`, release/9.1) returns `AVERROR_INVALIDDATA` there, where the specification says the mix SHOULD be ignored. It never reads the profile fields. Version 1 files read correctly. |
| **APAC encode and decode** (AudioToolbox, macOS 27.2.1; `apac_roundtrip.swift`, `afconvert`) | First, second and third order, stereo, 5.1, 7.1.4 and 9.1.6: encode, and decode with the same layout label and the same channel order. Each channel's own tone stays 38–60 dB above leakage from other channels. The LFE (low-frequency effects) channel loses a 277 Hz tone, as expected for a band-limited effects channel. The encoder chose lower rates than asked: 7.1.4 about 249 kbit/s; third order about 541 kbit/s. **Fourth order (25 channels) and 7.1.4 + third order (28 channels): refused** (error 561214580). **Channels labelled as objects, or first order + mono:** encoded, but saved as "Discrete Channels" with no labels. |
| **APAC → IAMF** | 7.1.4: AudioToolbox decode (24-bit) → channel reorder → FFmpeg IAMF (24-bit PCM) → libiamf 7.1.4: **all 12 channels bit-exact**. Third order: AudioToolbox decode → IAMF scene → all **16 substreams bit-exact**, and libiamf renders it to 7.1.4 and headphones. |
| **Channel order** | Apple's 7.1.4 is L R C LFE Ls Rs Rls Rrs Vhl Vhr Ltr Rtr, with sides before rears. That matches IAMF's order and libiamf's output. FFmpeg's 7.1.4 puts rears before sides, so the FFmpeg step needs `channelmap=0|1|2|3|6|7|4|5|8|9|10|11`. |
| AudioToolbox **render** of third-order APAC to 7.1.4 (`afconvert --mix -l Atmos_7_1_4`) | Works: a real sound-field decode, with LFE silent and heights fed. A render to "Binaural" produced 2 channels, but whether that is Apple's head-related (headphone) processing or a plain downmix was **not checked**. |

---

## 3. IAMF 2.0

### 3.1 What changed from 1.x (specification v2.0.0, final deliverable 10 August 2026; AOM announcement 23 November 2026)

- **Objects.** There is a new audio element type, OBJECT_BASED. Each element holds 1 object (mono) or 2 objects (coded as
  stereo). Positions are polar or Cartesian (8- or 16-bit) and can move through parameter blocks.
- **New profiles.**
  - Base-Advanced (3): up to 18 channels, objects; the first mix must be an object mix.
  - Advanced-1 (4): 18 channels; beds, sound-fields and objects in any mix.
  - Advanced-2 (5): 28 channels.
  - Simple (0), Base (1) and Base-Enhanced (2) remain, defined by the v1.0 errata and v1.1 texts.
- **New layouts.**
  - 10.2.9.3 (22.2) and 7.1.5.4 ("bottom" speakers).
  - The expanded set adds LFE-pair, Bottom-3/4, Top-1 and Top-5.
- **Two codecs in one file.** One of them must be LPCM (plain PCM). Only allowed with a second sub-mix, for example for
  system sounds.
- **Renderer.** The Open Audio Renderer (OAR 1.0) is the normative default where no other is signalled.
- **Metadata.** Metadata units (ITU-T T.35, tags), momentary loudness, and parameter blocks that can span frames or be
  left out.

### 3.2 Backward compatibility: the mechanism and its limits

**What the specification says.**
- Sequence header, section 3.4: "Parsers SHOULD discard the IA Sequence if they do not support the value indicated here"
  (this is the primary profile). The additional profile is "the same value as primary_profile" when the file complies only
  with the primary profile.
- The v1.0 errata already gives the intent in a note: a writer "can decide to set the primary_profile to 'Base Profile'
  while setting the additional_profile to 'HypotheticalProfile'".
- Version 2.0, section 4: "There SHALL be at least one Mix Presentation OBU that complies with the conformance points of
  the primary_profile."
- Version 1 parsers SHOULD skip what they do not understand:
  - unrecognised audio element types;
  - mixes that name an audio element they do not recognise;
  - reserved unit types (2.0's metadata units are reserved in 1.x);
  - unknown parameter-definition bytes;
  - unknown layouts.
- AOM's own test vectors use the same mechanism inside version 1 (000118: Simple plus Base; 000123: Base plus
  Base-Enhanced).

**What a version 1 player gets** is the fallback mix only. Nothing in 2.0 makes a version 1 player play objects.

**Limits found.**
1. **It is not automatic.** A file is playable by version 1 players only if all of these hold:
   - its primary profile is Simple or Base (v1.0 players know only those two; measured);
   - it carries a fallback mix that uses only version 1 features, one codec, and no 2.0-only parameter features;
   - the fallback holds the **whole** programme. For objects, that means a separate mixed-down bed, because an object's
     sound is not in the bed. This costs channels and file size.
2. **The channel budget is tight.** Advanced-2 allows 28 channels for the whole file, so the fallback eats into what the
   2.0 part can use:
   - 22.2 (24 channels) leaves room only for a stereo or mono fallback;
   - a 7.1.4 bed (12) plus a 5.1 fallback (6) leaves 10 objects.
3. **A lone-stereo fallback steals stereo playback** from 2.0 players (measured, section 2). Prefer a multichannel fallback
   such as 5.1 or 3.1.2, and put the 2.0 mix first.
4. **FFmpeg 9.1 refuses such files** (measured). The fix is small: skip such a mix instead of failing. It belongs upstream.
   Until it is fixed:
   - MeedyaMuxer must not use ffprobe or ffmpeg to read back, probe or remux its own 2.0 files;
   - verifying uses libiamf;
   - users of FFmpeg-based players will not be able to open the file.
5. **Devices are untested.** No source says Samsung TVs, YouTube or Chrome accept 2.0 files or follow the skip rules.
   - Android's Media3 IAMF module is built on libiamf (Android developers blog, January 2025).
   - Android 17's platform tree carries the iamf-tools decoder. iamf-tools says 2.0 decoding "will be added in a future
     release" (v3.0.0 notes) and lists "improves handling of unknown Descriptor OBUs".
   - The MP4 codecs string (`iamf.<primary>.<additional>.<codec>`) was not tested against browser support checks.

### 3.3 Who supports 2.0 today

| Software or device | Version 2.0 status | Source |
|---|---|---|
| libiamf (AOM reference decoder) | v2.0.0 on 21 September 2026, v2.0.1 on 29 October 2026; decodes objects, 22.2 and the Advanced profiles. **Measured.** | GitHub releases |
| iamf-tools (AOM encoder) | **Encoder** writes 2.0 from v3.0.0 (28 September 2026): Advanced profiles, objects, 10.2.9.3, 7.1.5.4, metadata units, several codec configs. v4.0.0 makes the Rust renderer ROAR the default; v4.1.0 adds a lighter encoder for a single audio element. **Decoder: 2.0 "in a future release".** Always builds FDK AAC (first study). | GitHub releases, CHANGELOG |
| FFmpeg 9.1 | Muxer writes Simple or Base only. Demuxer reads version 1 and **rejects files with 2.0 object mixes**. **Measured.** No renderer. | release/9.1 source |
| Android Media3 | IAMF module (1.5.0) built on libiamf; which libiamf version is in current releases was not checked | Android developers blog |
| Chrome, YouTube, Samsung 2025 TVs | Launched on 1.x; **2.0 support not found** | Google and Samsung 2025 announcements |

### 3.4 Can we create and verify a 2.0 file?

- **Create.**
  - FFmpeg: no.
  - iamf-tools: yes, but only on a developer machine (D-117), and it was not built in this pass.
  - Our own writer: yes. The test tool `iamf2scripts/obu.py` (about 140 lines of Python) parses the file's building blocks
    (OBUs), rewrites the profile fields and builds a new mix from an existing one. Writing objects from scratch (object
    element, position parameters, object audio frames) has **not** been built.
  - Cost of a production writer, layered on FFmpeg's version 1 output:
    - **M** for fallback and 22.2;
    - **L** with objects from ADM master files.
- **Verify.** Possible today with our own builds:
  - libiamf v2.0.x checks the 2.0 mix;
  - libiamf v1.0.1 checks that a version 1 player plays the fallback;
  - for both, check sample counts, never exit codes: all three decoders exit 0 on a refusal and leave a 44-byte WAV;
  - cross-check against AOM's 2.0 vectors and their reference renders (matched within 1 sample step, measured).

### 3.5 Policy, applying the owner's 6 December decision

The decision's condition holds, with the limits above. Applied as follows:

- **Sources that version 1 can carry fully** (everything in stages S0a, S0b and S1 of the first study): write version 1
  profiles. These files *are* valid 2.0 and play on version 1 and version 2 players. No setting is needed, because
  "version 1 only" would change nothing.
- **Sources that need 2.0** (22.2; ADM objects; later anything over 16 or 28 channels):
  - **default: 2.0 with a version 1 fallback mix**, made as follows:
    - primary profile Simple or Base;
    - the 2.0 mix first;
    - the largest multichannel fallback that fits the 28-channel budget, never a lone stereo element where avoidable;
  - **setting "Version 1 only"**: render the 2.0 content into a version 1 layout (9.1.6, 7.1.4 or a third-order
    sound-field), with the approximation statement.
- **Warning, shown with every 2.0 output.** Text: "This file uses IAMF 2.0 features. Players made for IAMF 1 will play its
  simpler [7.1.4 / 5.1 / stereo] mix instead. Some players, including ones built on FFmpeg, may refuse the file entirely
  until they are updated. Choose 'Version 1 only' for the widest playback."
- **Verification for every IAMF output:**
  - decode with libiamf v2.0.x (every mix);
  - for 2.0 outputs, also decode with libiamf v1.0.1 and check that the fallback plays at full length;
  - for version 1 outputs, also check that FFmpeg reads the file.

### 3.6 Packages for 2.0 (stage list)

| # | Package | Size | When |
|---|---|---|---|
| P1 | Specification text for the version policy above, the fallback rules, the channel budget and the warning wording (in MeedyaSuite-specs, section 5) | S | First stage |
| P2 | **Two-generation verifier**: ship libiamf v2.0.x (AAC-free) as the checker. Keep v1.0.1 (and v1.1.0) builds in tests and in the shared test files. Add tests from AOM vectors 000118, 000123, 000901 and 001002 and from `compat_s4.iamf`, with expected hashes. | S | First stage |
| P3 | First-study S0a/S0b through FFmpeg, unchanged. Version 1 output, labelled "IAMF" | M + M | First stage |
| P4 | **Our 2.0 writer, step 1** (Python in MeedyaMuxer). Takes FFmpeg's version 1 output as the fallback. Adds a 10.2.9.3 bed element and a 2.0 mix. Sets primary and additional profiles. Enforces the budget and the mix order. Source: 22.2 AAC broadcasts, which FFmpeg decodes. | M | Next package after P3: the first one that writes 2.0 features |
| P5 | Writer step 2: objects from ADM master files (positions from the ADM XML), fallback rendered with libiamf or OAR | L | With first-study stage 2/3 |
| P6 | Upstream FFmpeg patch: skip mixes that name unknown audio elements | S | Any time; removes limit 4 |
| P7 | Device trials: Samsung TV, Android (Media3 and the platform decoder), Chrome, YouTube upload, MP4 codecs string | S | When a device is available |

Until P6 lands and the devices are known, files from P4 and P5 carry the warning, and "Version 1 only" stays one click away.

---

## 4. Apple Spatial Audio to IAMF

### 4.1 What Apple's spatial audio is

| Thing | What it carries | Source |
|---|---|---|
| **APAC** (Apple Positional Audio Codec), `apac` | A lossy codec that can mix channels, objects and ambisonics in one stream. Apple's HLS (streaming) specification lists it as a "multi-format audio codec", codec string `apac.31.00`. Example: Apple Immersive Video `CHANNELS="20/3OA/BED-4"`. Rates: 1OA 192–384, 2OA 240–512, 3OA up to 768 kbit/s. Must be fragmented MP4 for HLS; in-stream loudness and dynamics data. Decodes on all Apple platforms except watchOS. | Apple HLS Authoring Specification; WWDC25 "Meet Apple Spatial Audio Format and APAC" |
| **ASAF** (Apple Spatial Audio Format) | A production master: PCM plus metadata in a Broadcast Wave file. Up to seventh order "plus hundreds of objects". Apple Immersive Video ships fifth order plus 15 objects (51 signals) at about 1 Mbit/s in APAC. Made with Apple's free Pro Tools plug-ins and DaVinci Resolve. **No published specification found** (D-026 waits for a real file). | Same session; Apple forum thread 801541 |
| **iPhone spatial recordings** (iOS 18 and later; MOV) | A stereo AAC track for compatibility, plus an **APAC first-order sound-field** track (PCM during ProRes recording), in an alternate track group. Also a **metadata track** with "Audio Mix" tuning (dialogue and ambience gain and EQ). | WWDC25 "Enhance your app's audio recording capabilities" (session 251) |
| **Audio Mix** (`AUAudioMix`, macOS/iOS 26) | Takes the first-order recording. By default it outputs "FOA + mono foreground": 4 channels of ambience plus 1 channel of dialogue. With spatialization on, it renders to 5.1, 7.1.4 and other layouts. | macOS 27.2 SDK `AudioUnitProperties.h`; session 251 |
| **Apple Music Dolby Atmos** | E-AC-3 with JOC (Dolby Digital Plus with Atmos objects), signalled `ec-3` with `CHANNELS="16/JOC"`. FairPlay copy protection. | HLS Authoring Specification |
| **Apple "Spatial Audio" playback** | Apple's renderer, with head tracking and personal ear and head shapes, applied when playing any of the above (and stereo or 5.1). It is a way of listening, not something stored in the file. | Session 223 |

### 4.2 What this Mac can do (measured, section 2)

- **Decode APAC** with fixed layouts: stereo to 9.1.6, and first to third order. The layout is reported and the channel
  order is kept.
- **Render APAC to another layout** on request, for example third order to 7.1.4.
- **Encode APAC** with the same fixed layouts.
- **Objects cannot be written** through the public interface: object labels are dropped. Fourth order and mixed bed plus
  sound-field tracks are refused.
- **Not tested here:** how the decoder presents a real object-carrying APAC file (Apple Immersive Video or ASAF), because we
  have none and cannot make one.

### 4.3 How Apple content maps to IAMF

| Source | IAMF mapping | Fidelity | Profile |
|---|---|---|---|
| iPhone recording (APAC first order) | Sound-field element, first order | **Exact copy of macOS's decode** (APAC itself is lossy, as recorded). Lost: Audio Mix tuning, the stereo AAC track (keep it as a separate ordinary track) | Simple (version 1) |
| Same, with Audio Mix applied | Two elements: first-order ambience plus a mono dialogue bed. Two mixes: "as recorded" and "dialogue boosted" (element gains) | Approximate: Apple's separation, rendered once | Base (version 1) |
| APAC beds (stereo to 9.1.6) or sound-fields of orders 1–3 | Channel element (9.1.6 uses the expanded layout) or sound-field element | Exact copy of the decode (measured for 7.1.4 and third order) | Simple / Base-Enhanced |
| APAC with objects (Apple Immersive Video, ASAF delivered as APAC) | Ask macOS for a **render**: third-order sound-field (16 channels) or 7.1.4 / 9.1.6 bed | **Approximate.** Fifth order becomes third order. Objects are blended into the sound-field or speakers. Apple's head-tracked room and reflection cues, per-object width and direction, and listener-selectable alternative experiences are lost. | Version 1 |
| Same, as real IAMF 2.0 objects | Only if Apple ever exposes object signals and positions publicly. Even then, 51 signals exceed IAMF's 28. | Not possible today | Advanced-2 |
| Apple Music Atmos and any FairPlay-protected track | None | **Refused**: copy-protected | — |
| Dolby Atmos files the user owns (E-AC-3 JOC, TrueHD) | First-study rules: 5.1 core or 7.1 bed. Whether AudioToolbox will hand an app a 7.1.4 Atmos render, and whether Dolby's terms allow saving it, is **still unverified**. | Approximate | Version 1 |

### 4.4 Licensing and terms

- AudioToolbox and AVFoundation are public macOS interfaces. Calling them to decode, render or encode APAC needs no
  separate licence and ships nothing of Apple's: the codec stays in macOS. The usual Apple SDK terms apply, so only public
  interfaces are used.
- **Mac only.** Windows or Linux versions cannot decode APAC (consistent with D-027).
- **Copy protection is never worked around.** FairPlay content is refused, which the owner's lawfulness principle already
  covers.
- **Not planned:** decoding APAC by any route other than Apple's frameworks (no reverse engineering).
- IAMF output carries no Apple or Dolby branding. The output is named "IAMF", as settled in the first study.

### 4.5 Staged plan

| Stage | Contents | Size | Tests with generated files | Stays unverified |
|---|---|---|---|---|
| A0 | Detect APAC tracks, their layout and the iPhone pattern (APAC + AAC + metadata track); reuse D-081's handling | S | Yes: `apac_fixture.swift` and the APAC files from this pass | Real iPhone files with the Audio Mix metadata track |
| A1 | APAC fixed layouts → IAMF: decode to 24-bit with AudioToolbox, map channels, write through the P3 route, verify bit-exact against the AudioToolbox decode | M | **Yes** (measured for 7.1.4 and third order) | 9.1.6 through FFmpeg's writer |
| A2 | iPhone recording with Audio Mix → two-element IAMF with an "as recorded" mix and a "dialogue boosted" mix | M | Partly: the structure can be made; the separation cannot be generated | `AUAudioMix` output quality and its metadata on real recordings |
| A3 | APAC with objects / Apple Immersive Video → macOS render to third order or 7.1.4 → version 1 IAMF, with the approximation statement | M | No: needs a real file (D-026) | Whether the decoder renders object content for an app at all, and to which layouts |
| A4 | Real objects into IAMF 2.0 | — | — | Waits on Apple exposing objects |

MeedyaConverter (Swift) can call AudioToolbox directly. MeedyaMuxer calls it through its existing Swift helper or
`afconvert`.

**Possible extra (not asked for):** IAMF to APAC for Apple devices is technically the reverse of A1, because this Mac
encodes APAC.

### 4.6 Notice wording (shown before the job, in the Run Log, and in the track title or comment)

- **iPhone or fixed layout:** "This Apple Spatial Audio track was decoded by macOS and saved as IAMF with the same
  [sound-field / speaker layout]. The sound is exactly what macOS decodes. Apple's own extras (its dialogue and background
  'Audio Mix' settings) are not carried, and IAMF players do their own head tracking, if any. The original is unchanged."
- **Objects:** "This track uses Apple's object-based spatial audio, which only Apple's software can place. macOS has mixed
  it into a [third-order sound-field / 7.1.4 speaker mix] for the IAMF file. Sounds that were placed precisely around you
  are now spread more broadly, and any choices the original offered the listener are gone. The original is unchanged."
- **Protected:** "This track is copy-protected (for example from Apple Music), so it cannot be converted."

---

## 5. One specification for every MeedyaSuite app

- **MeedyaSuite-specs** is still empty (no commits). Proposed layout:
  - `iamf/`:
    - the first study's rules;
    - this report's version policy, fallback rules, channel budget and warnings;
    - the quality statements, word for word;
    - layout and channel-order tables;
    - test-file generators with expected hashes, including `compat_s4.iamf`;
    - the pinned decoder builds (libiamf v1.0.1 `b107327`, v1.1.0 `f06e919`, v2.0.x `67eaf12`) and their build lines.
  - `apple-spatial/`:
    - APAC detection;
    - the Apple ↔ FFmpeg ↔ IAMF channel maps;
    - the AudioToolbox calls;
    - stages A0–A4 and the notices.
- **Each app** records a decision file that **points** to a MeedyaSuite-specs commit hash, never a copy. Each app runs the
  same test files in its own tests.
- **Where code lives.**
  - MeedyaMuxer: FFmpeg route plus the Python writer (P4/P5).
  - MeedyaConverter: Swift, the same rules; its APAC decode is native.
  - MeedyaSuite-core: Rust, the long-term shared writer (with AOM's ROAR renderer) once its Swift connection exists.
  - MeedyaPlayer: could play IAMF through libiamf.
  - MeedyaManager and MeedyaDB: labels and detection only.
- **MeedyaConverter is out of step in two places.**
  - Its "libiamf encoder" mapping (first study).
  - Its help page `Resources/Help/audio-format-compatibility.md` presents conversions to Atmos and MPEG-H that the
    lawfulness principle rules out.

  Each needs a tracker issue in MeedyaConverter.

---

## 6. Owner question (one)

**Q1. Should the "IAMF 2.0 by default where compatible" decision still stand, now that FFmpeg-based players are known to
refuse those files?**

- **Background.**
  - On 6 December you decided that new IAMF files should use version 2.0 by default when version 1 players can still play
    them, with a setting for "version 1 only".
  - 2.0 can be made playable on version 1 players: the file carries a simpler extra mix for them. AOM's version 1 decoders
    played that mix in my test.
  - But **FFmpeg, the engine inside many desktop players and inside MeedyaMuxer itself, refused the file outright**
    (measured).
  - This only matters for sources that actually need 2.0: positioned sounds from studio ADM master files, and 22.2
    broadcasts. Ordinary 5.1, 7.1.4 and sound-field sources stay version 1 files, which play everywhere, whatever is chosen.
  - For 22.2, the room left by IAMF's 28-channel limit means the simpler mix can only be stereo.
- **Options.**
  - **(a) Recommended: keep the decision as it is.** Those sources get 2.0 with a simpler mix for older players, plus the
    warning in section 3.5. "Version 1 only" stays one click away. Nothing is lost by default, and anyone whose player
    refuses the file can redo it.
  - (b) Make version 1 the default for those sources until FFmpeg is fixed, with 2.0 as the setting. Every file opens
    everywhere, but by default positioned sounds are blended into speakers and 22.2 is reduced to 9.1.6.
- **Recommendation: (a)**, and send the small FFmpeg fix upstream (P6).

Everything else is settled by existing decisions and principles (section 7).

## 7. Settled from the owner's principles (listed, not asked)

- **Version 1 output** for all sources version 1 can carry fully. This is the owner's decision applied: those files are
  valid 2.0 too.
- **The primary profile is Simple or Base, never higher**, so that version 1.0 players work (measured).
- **Every 2.0 output is checked with a version 1 decoder as well as a version 2 decoder.** It fails the job if the fallback
  does not play (D-082 pattern: never a silent loss).
- Apple content: conversion is opt-in per job, the original is never changed (D-030), and the statements are shown before
  the job.
- Copy-protected tracks are refused. There is no reverse engineering of APAC or of Dolby, DTS or Auro decoders
  (lawfulness).
- APAC is decoded only through Apple's frameworks and is Mac-only (D-027).
- ASAF: nothing is built until a real file is supplied (D-026).
- No FDK code ships. iamf-tools is used on developer machines only (D-117).

## 8. Tracker issues to open (each in the same action as this report is adopted)

1. MacRemuxHelper #345 comment: the version policy, P1–P7, and the `compat_s4.iamf` evidence.
2. Two-generation verifier (P2).
3. IAMF 2.0 writer step 1 (P4), and step 2 with ADM objects (P5).
4. Upstream FFmpeg: ignore mixes that name unknown audio elements (P6).
5. Device trials for 2.0 files and the MP4 codecs string (P7).
6. Apple stages A0–A3, and a real iPhone spatial recording plus a real Apple Immersive Video sample from the owner.
7. Whether AudioToolbox's "Binaural" render is Apple's headphone processing or a downmix.
8. MeedyaConverter: the help page's Atmos and MPEG-H conversion claims, and the earlier "libiamf encoder" mapping.
9. Carried over from the first study: the libiamf crash on 24-bit FLAC, and 9.1.6 through FFmpeg.

## 9. Files from this pass

- Test tools:
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2scripts/obu.py`: lists a file's building blocks (OBUs) and
    makes backward-compatible variants.
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2scripts/apac_roundtrip.swift`: APAC encode and layout check.
    Its built-in correlation printout is faulty: ignore it, and use `chanmap.py` instead.
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2scripts/chanmap.py`: per-channel tone analysis.
- Backward-compatibility test files:
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2test/compat_s4.iamf` (primary Simple, additional Advanced-1)
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2test/compat_b4.iamf` (primary Base)
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2test/compat_be4.iamf` (primary Base-Enhanced)
  - `/private/tmp/claude-501/s/905453578315/scratchpad/iamf2test/nofall_s4.iamf` (no fallback mix; plays silent on
    version 1 decoders)
- APAC and APAC-to-IAMF files:
  - `/private/tmp/claude-501/s/905453578315/scratchpad/apactest/a714.mp4` and
    `/private/tmp/claude-501/s/905453578315/scratchpad/apactest/hoa3.mp4` (APAC sources)
  - `/private/tmp/claude-501/s/905453578315/scratchpad/apactest/a714.iamf` and
    `/private/tmp/claude-501/s/905453578315/scratchpad/apactest/hoa3.iamf` (IAMF results)
- Old decoders:
  - `/private/tmp/claude-501/s/905453578315/scratchpad/libiamf-old/iamfdec-v1.0.1`
  - `/private/tmp/claude-501/s/905453578315/scratchpad/libiamf-old/iamfdec-v1.1.0`
- FFmpeg source read: `/private/tmp/claude-501/s/905453578315/scratchpad/ffsrc/iamf_parse_9.1.c`

## Sources

- IAMF v2.0.0 specification (sections 3.4, 3.6, 3.7, 4, 7.4.1, 9): https://aomediacodec.github.io/iamf/ ; v1.0.0-errata (3.4 profile note, ignore rules): https://aomediacodec.github.io/iamf/v1.0.0-errata.html
- AOM announcement, 23 November 2026: https://aomedia.org/blog%20posts/AOMedia-Advances-Immersive-Audio-with-IAMF-v2/ ; coverage: https://linuxiac.com/?p=223838
- libiamf releases v1.0.1, v1.1.0, v2.0.0, v2.0.1 and test vectors (`tests/test_000118`, `000123`, `000710`, `000901`, `001002`): https://github.com/AOMediaCodec/libiamf/releases
- iamf-tools releases and CHANGELOG (v3.0.0, v4.0.0, v4.1.0): https://github.com/AOMediaCodec/iamf-tools/releases , https://github.com/AOMediaCodec/iamf-tools/blob/main/CHANGELOG.md
- FFmpeg `libavformat/iamf_parse.c`, branch release/9.1: https://github.com/FFmpeg/FFmpeg
- Android: Media3 1.5.0 IAMF module: https://android-developers.googleblog.com/2025/01/media3-150-whats-new.html ; platform iamf-tools decoder: https://android.googlesource.com/platform/external/iamf_tools/+/refs/heads/android17-release/docs/iamf_decoder_interface.md
- Chrome and Android Eclipsa announcements (2025): https://9to5google.com/2025/01/19/eclipsa-audio-google-chrome-android/ ; https://opensource.googleblog.com/2025/01/introducing-eclipsa-audio-immersive-audio-for-everyone.html
- Apple: "Meet Apple Spatial Audio Format and APAC": https://developer.apple.com/videos/play/meet-with-apple/223/ ; WWDC25 session 251 (spatial audio recording, Audio Mix): https://developer.apple.com/videos/play/wwdc2025/251/ ; HLS Authoring Specification: https://developer.apple.com/documentation/http-live-streaming/hls-authoring-specification-for-apple-devices ; ASAF documentation thread: https://developer.apple.com/forums/thread/801541 ; Mix coverage: https://www.mixonline.com/business/apple-introduces-new-spatial-audio-format
- macOS 27.2 SDK headers: `CoreAudioBaseTypes.h` (`kAudioFormatAPAC`, HOA and Atmos layout tags, `kAudioChannelLabel_Object`), `AudioCodec.h` (APAC dynamics default), `AudioUnitProperties.h` (`kAUAudioMixProperty_*`)
