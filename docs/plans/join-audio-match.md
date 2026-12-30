# Joining: convert mismatched audio so clips can be joined (plan)

**Closed:** built (`131d8158`, `d186d012`), internal builds only; #661.

Status: planned, 20 December 2026; point-in-time, not maintained; decisions D-485 to D-488; issue #661. Nothing built. Code read at `origin/b91-crop` (25879305).
Tracker: MeedyaSuite/MeedyaMuxer#661. Owner answers (20 Dec 2026) are recorded as D-485 (DTS may be created in joins; the matching format is pre-selected, FLAC offered beside it), D-486 (night-mode is an agreed loss, all other unique features block), D-487 (ask each time, plus a Setting whose default is "Match the format of most of the running time"), D-488 (approximate matrix upmix, labelled, matrix mark listed as a loss). Where the text below says the pre-selected choice is lossless FLAC when a clip loses quality, the owner's answer overrides it: the matching format is pre-selected and FLAC is one click away. Model tiers: Opus plans and reviews; Sonnet builds.

## 1. The request and the owner's direction

- Case A: joining three clips. Clips 1 and 2 have Dolby Digital 5.1 (side) at 448 and 384 kbit/s as audio track 1;
  clip 3, much the longest, has DTS 5.1 (side) at 768 kbit/s. Could clips 1 and 2 be converted to DTS 5.1 to match?
- Case B: one clip's track is stereo with a mark saying it holds matrixed surround; the longest clip is 5.1. Could
  the matrix be used to upmix the stereo to 5.1 so the clips can be joined?
- Owner direction (quoted): "we should do this wherever possible (if the desired destination format is something we
  can encode to without losing spatial etc (same principles as before))", then "*without losing spatial, matrix or
  other 'unique' features". So the feature is wanted for ANY mismatched audio track, not only DTS, gated by:
  a conversion is allowed only when the target keeps every distinctive feature of the source; otherwise it is refused
  with a plain reason and the join behaves as today.

The gate list (each term in plain words):

| Feature | What it is |
|---|---|
| Spatial or object sound | Dolby Atmos (in Dolby Digital Plus "JOC" or TrueHD), DTS:X, IAMF (Eclipsa), Auro-3D: sound with height speakers or movable "objects" on top of the ordinary channels |
| Matrixed surround | Extra channels folded into fewer channels by a fixed recipe, for a receiver to unfold: Dolby Surround / Pro Logic (surround hidden in stereo), Dolby Digital EX and DTS-ES Matrix (a back-centre channel hidden in the two surround channels). DTS Neo:6 is a receiver mode, not a mark in the file |
| Headphone or binaural marks | A mark saying the stereo was made for headphones (Dolby Headphone, DTS Headphone:X) |
| Channel layout and LFE | Which speakers there are (for example 5.1 with side surrounds) and the low-frequency effects (subwoofer) channel |
| Dialogue level ("dialnorm") | A number in Dolby and DTS sound telling the receiver how loud speech is, so it can play every programme at the same speech loudness |
| Downmix levels | Numbers telling a player how loud to make the centre and surrounds when folding 5.1 down to stereo |
| Dynamic range values ("night mode") | Per-moment instructions a receiver can use to squeeze loud and quiet parts closer together |
| Other special details | Service type (commentary, description), mixing level and room type, copyright marks, and similar |

## 2. What exists today (read from code, not from documents)

The join engine ALREADY converts mismatched audio, with approval (D-002, D-005, D-007, D-008, D-016):
- `check_join_clips` (src/engine/remux_helper.py) tries every clip as "the one to match", orders them by running
  time covered (`clips_by_format_coverage`), and offers each workable choice in the "Choose how to join the audio"
  box (`ConversionPrompt`, src/apple/MacRemuxHelperApp.swift). A lossy-to-lossy choice is labelled "Convert anyway"
  with "⚠ Some of this audio is already compressed, so converting it lowers its quality again."
- Targets are only `JOIN_AUDIO_TARGETS` = Dolby Digital (640 kbit/s), Dolby Digital Plus (768), PCM 16/24-bit.
- `compare_join_clip` produces the sentence the owner saw: "<clip> audio differs, and DTS 5.1(side) cannot be
  produced." whenever the clip to match is not in that table or has object sound.
- Dolby targets copy the matched file's Dolby settings (`join_dolby_plan`, `audio_reencode.carried`); what cannot be
  carried becomes a loss item the person must agree to (D-113). Object sound is never converted (`has_object_audio`).
- Speaker differences: "Keep speakers" (default, D-016) or "Upmix or downmix", which uses FFmpeg's `surround` filter.
- For case A today the person gets: "Convert to uncompressed audio (PCM)" (recommended: all clips to 24-bit PCM, no
  added loss, large) or "Convert anyway: match clip 1" (re-encode the LONG clip's DTS to Dolby Digital 640: worst).

Decisions that bind this work (quoted):
- D-008: "lossless PCM by default, and also another clip's format. DTS is never created." Rules out: "creating DTS
  with the experimental encoder." D-009: "DTS 1509 only if DTS were offered". D-327 (oversized re-encode, not joins):
  "no DTS target (FFmpeg's DTS encoder is experimental)". **The DTS part of the request needs a new decision that
  supersedes D-008 in part.** The owner's new direction is the reason to ask; it is quoted in the question.
- D-117 is about FDK AAC only (no FDK install or build flow); it does not mention DTS. D-308 forbids shipping
  "unlicensed or reverse-engineered code to get round a block". FFmpeg's DTS encoder is FFmpeg's own LGPL code.
- D-018: spatial sound stays untouched on its own track (not built; issue #47). D-044: every flag is kept or the
  person is told. D-113: losses listed with value, effect and severity; what is shown is what is approved.
- D-155 / D-310: DTS-UHD and DTS:X are never rewritten. D-307: conversion logic built once, centrally
  (MeedyaSuite-core where possible; that repository is not visible to this account, so the portable rules go to
  MeedyaSuite-specs #9's shared vocabulary until it is).

## 3. Measured facts (20 December 2026, FFmpeg 9.1)

- The shipped LGPL FFmpeg (`build/tool-builds/b90-inputs-20261217/ffmpeg-lgpl-9.1-macos-arm64/bin/ffmpeg-lgpl`,
  configured `--disable-gpl`) and Homebrew's both contain `dca` (DTS core encoder), marked experimental ("X"): it
  refuses to run without `-strict -2`. So it is in the public app AND the Plus copy; no extra build is needed.
  Also present in both: ac3, eac3, flac, alac, aac, aac_at, libopus, opus (experimental), truehd and mlp (experimental).
- `dca` takes only mono, stereo, quad(side), 5.0(side), 5.1(side); no 5.1 with back surrounds, no 6.1 or 7.1; sample
  rates up to 48 kHz; 32 to 3840 kbit/s (384 kbit/s refused for 5.1; 768 and 1509 work; ffprobe reports 1509 as 1536).
- Its frame header is fixed (read in FFmpeg's `libavcodec/dcaenc.c`): dialogue normalisation 0 (no attenuation,
  which our reader treats as Dolby -31), no embedded downmix, no dynamic range, not DTS-ES, "16-bit source", no CRC.
  No options other than `dca_adpcm`. So FFmpeg's DTS cannot carry a Dolby dialogue level other than -31, a Surround
  EX mark, custom downmix levels or night-mode values.
- Our own DTS reader (`audio_reencode._dts`) already reads the DTS dialogue level and DTS-ES / Lt-Rt marks.
- Encoder start-up delay: decoded DTS output is 512 samples (10.7 ms at 48 kHz) late against its input; Dolby
  Digital and Dolby Digital Plus 256 samples (5.3 ms). Measured on raw streams. The join's conversion check compares
  packet times only, so whether today's Dolby conversions shift sound by 5.3 ms inside a join is NOT VERIFIED.
- Rough quality (waveform signal-to-noise of a second encode against the decoded Dolby Digital 448 source, noise and
  tone test signal; NOT a listening test): DTS 768 17.4 dB, DTS 1509 18.2 dB, Dolby Digital 640 20.4 dB,
  Dolby Digital Plus 768 20.1 dB, FLAC 119 dB (exact). FFmpeg's DTS maker is the weakest of the lossy choices, and
  buys nothing over the source except matching.
- Case B: FFmpeg's `surround` filter (LGPL, in the shipped build) is a general upmixer, not a matrix decoder. Test:
  5.1 tones folded to Dolby-matrix stereo with `aresample matrix_encoding=dolby`, then upmixed: the centre-only tone
  came out equally in left, centre and right (-36 dB each); the surround-only tone came out only 3 dB louder in the
  surrounds than in the fronts. A real Pro Logic II decoder steers both far more cleanly.
- No Dolby Pro Logic / Pro Logic II / IIx / DTS Neo:6 decoder exists in FFmpeg or MKVToolNix. Those decoders are
  licensed, trademarked products; using them would need a licence (D-308 "blocked: licence or patent" for that part).
  The basic passive Dolby Surround recipe (centre = L+R, surround = L-R, delayed and filtered) is old published maths
  that we could write ourselves; whether any patent still applies is NOT VERIFIED.
- Flags that say "matrixed": Dolby Digital / Plus `dsurmod` = 2 ("Dolby Surround encoded", stereo only) and
  `dsurexmod` (Surround EX / Pro Logic IIx/IIz, 5.1), `dheadphonmod`; DTS core channel arrangement 4 ("Lt/Rt") and the
  DTS-ES bit. AAC, MP3, PCM, FLAC and Opus have no such mark; MKV and MP4 have no container field for it. Our code
  reads all of these (`audio_reencode.read_frame`, `flagged_matrix`).
- Licence and patents for DTS encoding: FFmpeg's `dca` is LGPL code shipped already. Whether DTS Coherent Acoustics
  core patents still apply anywhere could not be verified (no authoritative list found). This is a risk for the
  owner to weigh, not legal advice. It is not a D-308 block on present facts: the encoder exists and its code licence
  is fine. Other tools: MKVToolNix never re-encodes; HandBrake has no DTS encoder (passthrough only); commercial DTS
  encoders (DTS-HD Master Audio Suite, Minnetonka SurCode) are paid products.

## 4. Options for case A, ranked against the owner's goal (one joined file, consistent track 1)

1. **Lossless common target (FLAC), offered and pre-selected when any converted clip is lossy.** No added loss for
   any clip, layout and LFE kept; about half the size of today's PCM choice. Loses Dolby/DTS details (dialogue level,
   marks), so the gate applies to it as to every target.
2. **Convert the short clips to the long clip's format (owner's idea: Dolby Digital -> DTS 5.1).** One consistent DTS
   track; re-encodes only the short running time; a second round of lossy compression on those clips. Allowed only
   when the gate passes: layout is one `dca` holds, sample rate at most 48 kHz, and the Dolby dialogue level is -31
   or can be written into the DTS header ourselves (a 4-bit field, frames have no CRC) and checked by decoding; a
   Surround EX mark only if the DTS-ES bit can be set and verified; downmix levels only if they equal what a DTS
   player does by default (NOT VERIFIED which that is). Rate 1509 kbit/s per D-009.
3. Keep today's PCM choice (lossless, large).
4. Two tracks, each silent where its clip is absent (D-018 style): no loss but no single consistent track; players
   switch badly. Already a decision, not built (#47).
5. Re-encode the long clip down to the short clips' format (today's "Convert anyway: match clip 1"): most running
   time loses quality. Keep it offered but never recommended.

Recommended design: extend the existing "Choose how to join the audio" box rather than invent a new place. For each
mismatched output track: the "match the format most of the running time uses" choice now also works for DTS (and
FLAC, later AAC/MP2 per #40, Opus), and a "Lossless FLAC" choice joins PCM. Pre-selected choice: the majority format
when no clip loses quality (today's rule), otherwise lossless FLAC. Every choice that fails the gate is not shown;
its reason appears in the differences list. One central table, "what each target carries", drives the gate.

## 5. Case B: matrixed stereo joined to a longer 5.1 clip

- Today this join already works with "Keep speakers" (stereo goes to front left and right, other speakers silent;
  the matrix sound is untouched but nothing unfolds it) or "Upmix or downmix" (FFmpeg `surround`, approximate). In
  both, the "Dolby Surround" mark is lost because a 5.1 track cannot carry it; today that is not listed.
- The mark carries no extra data: it only says the stereo was matrix-encoded. True unfolding needs a Pro Logic II or
  Neo:6 decoder, which we cannot ship (licence). What we can honestly offer is an approximate upmix (FFmpeg
  `surround`, or our own passive matrix recipe after research), labelled as invented channels.
- Recommended: default stays "Keep speakers"; when the stereo carries a matrix mark, the upmix choice is renamed
  "Approximate surround upmix (not Dolby Pro Logic)" with one line saying the surround channels are estimated, and the
  lost mark is listed as a loss to agree to. Down-converting the long 5.1 clip to matrix stereo stays not offered as a
  recommendation (it changes most of the running time).

## 6. How it fits the engine

- Engine (`src/engine/remux_helper.py`): add `dts` and `flac` to `JOIN_AUDIO_TARGETS`; a `join_target_gate(track,
  target, settings)` returning refusal reasons from the central table (in `src/engine/audio_reencode.py`, ported to
  core later, D-307); `convert_join_audio` passes `-strict -2 -b 1509k` for DTS, `-c flac` with the source's bit depth
  (24-bit for decoded lossy), keeps sample rate and exact layout (5.1(side)), trims the encoder start-up delay so the
  sound stays in sync (DTS 512 samples, verify Dolby 256), and checks sync by decoding and lining up the sound (to
  1 ms), not only by packet times. DTS header step: write the dialogue level (and DTS-ES bit if approved) into each
  frame, then read it back with our reader. Loudness is never changed.
- Run Log wording (example): "Clip 1, audio track 1: Dolby Digital 5.1 448 kbit/s re-encoded to DTS 5.1 1509 kbit/s
  to match clip 3. This is a second round of lossy compression: some quality is lost for good. Kept: speakers 5.1
  (side surrounds), dialogue level -27 dB. Not kept (agreed): night-mode values."
- Swift: `ConversionPrompt` lists the new choices with a one-line quality note; when two or more output tracks differ,
  one popup per track ("Convert this track to: keep / most of the running time's format / DTS / Dolby Digital /
  FLAC / PCM") with the rate and speakers shown. The pairing sheet (`choosePairing`, being made to fit on branch
  b91-pairing-fit) is NOT changed in stage 1; a later optional "will be converted" note per cell goes in after that
  branch lands, to avoid conflicts.
- Tests (generated media, FFmpeg can make all of them): tiny AC-3 5.1(side) with dialnorm -27 and -31, AC-3 with
  Surround EX, DTS 5.1(side) 768, DTS 5.1(back), AC-3 stereo with Dolby Surround mark, Atmos-labelled stand-in; check
  every gate refusal message, the DTS header values read back, sync to 1 ms, the loss list and Run Log text. Check
  the result with an independent decoder (libdca-based tool, test-only, already allowed for test discs by the owner;
  confirm it covers this).

## 7. Stages (Sonnet builds, Opus reviews; retry limit 2 per stage)

| Stage | Work | Effort |
|---|---|---|
| 0 | Owner answers; new decisions (supersede D-008 in part); update #38/#40/#47/#211 | Opus, short |
| 1 | Central "what each target carries" table + gate, with tests | Sonnet, 1 day |
| 2 | FLAC join target (lossless choice beside PCM) + encoder-delay and decoded-sync check for all lossy targets | Sonnet, 1 day |
| 3 | DTS join target: `-strict -2`, layouts, 1509 kbit/s, dialogue-level header write and read-back, tests | Sonnet, 1.5 days |
| 4 | Swift: new choices and per-track target in the conversion box; guide text | Sonnet, 1 day |
| 5 | Case B: matrix mark detection in the speaker choice, renamed approximate upmix, loss item; passive-recipe research | Sonnet 1 day + Opus research |
| 6 | Cross-LLM review (Codex), docs, Run Log, guide, changelog | Opus + Sonnet, 0.5 day |

## 8. Risks

- DTS quality from FFmpeg's experimental encoder is basic; it may also have untested faults ("experimental").
- DTS patents: status not verified (owner's risk call). DTS name used only as the format's name.
- Encoder start-up delay: if not trimmed, converted clips play 5 to 11 ms late; today's Dolby path needs checking.
- Mixed DTS rates in one track (768 from clip 3, 1509 converted) are fine in MKV; MP4/MOV hold one description per
  section and need a test.
- A strict reading of the gate would refuse every conversion of Dolby sound, because no FFmpeg encoder writes
  night-mode values (D-006, D-327 measured). That is owner question 2.

## 9. Owner questions (answered 20 December 2026; see D-485 to D-488)

1. DTS creation versus D-008. 2. Which features block a conversion and which become a listed loss. 3. Ask each time
or a Setting. 4. Matrixed stereo upmix.

## 10. Review fixes to stages 1 and 2 (20 December 2026)

An independent Opus review found five serious faults; all are fixed in the engine and covered by tests (decision D-490 corrects one sentence of D-489).
- Dolby targets write the settings of the file being matched, so a label the clip states and that file lacks would have been lost without a word. `join_gate` now refuses the match for every such label except the Dolby Surround mark and lists night-mode values and the mark as losses to agree, one id per clip ("audio track 2: dialogue level in clip 2").
- FLAC: each FLAC encode has its own setup data (checksum, length, block sizes), and a stream cannot change bit depth. Fixed, not withdrawn: the join compares only sample rate, channels and bits per sample; the bit depth comes from the matched FLAC (16 or 24); silence is never made as FLAC; after the join the stated length, checksum and block sizes of the FLAC track are corrected. Proved by real joins decoded sample for sample (`tests/test_join_flac_end_to_end.py`).
- The join now knows its output container. FLAC is offered only for MKV; MOV refuses FLAC, and an MP4 join cannot line FLAC sound up (`check_join_sound`), so the reason is listed under "Not offered".
- `check_join_clips` no longer fails when only a match of a non-majority clip is possible.

## 11. Stage 3 as built (20 December 2026)

- Measured on FFmpeg 9.1 (raw streams, noise 5.1 source, lined up sample by sample): start-up delay Dolby Digital 256, Dolby Digital Plus 256, DTS 512 samples. FFmpeg's Dolby encoders RECORD their 256 samples in the file (initial padding: MKV codec delay, MP4 edit list) and the join keeps that offset by placing the pictures about 5 ms later, so joined Dolby sound was already in sync (about +0.3 ms in MP4 and MOV, 0.00 in MKV) before stage 3. (The first version of this section said it was "256 samples late"; that was wrong.) DTS records nothing, so its 512 samples are removed by a trim (`JOIN_ENCODER_TRIM`) and a joined DTS conversion then plays at 0.00 ms.
- Review round 1 of stage 3 found the first version trimmed Dolby as well, which made converted Dolby sound 5.00 ms EARLY against its own pictures (DTS clip converted to match AC-3: -5.00 ms MKV, -5.02 MP4/MOV; converted clip first: -5.33 / -5.00) and dropped 5.3 ms of real sound for nothing. Fixed: no trim for Dolby, trim only for DTS; after the fix the same joins measure 0.00 ms (MKV) and +0.33 ms (MP4, MOV). Real start-up sound is dropped only where a trim is applied (DTS: the first 10.7 ms), and where a last DTS frame cannot fit (below).
- DTS frames are 512 samples and the encoder records no end trim, so a converted clip whose sound ended with its pictures could run up to 10.6 ms past them, and the join (which allows 6 ms) refused a first or middle clip ("Video or audio overlaps at the boundary"; measured at 25 fps in MKV and MP4: 3.0 s and 2.52 s failed, 3.04, 3.1, 3.2 s passed). Fixed by `join_dts_end_cut`: the sound is cut to the whole number of frames that ends no more than 4 ms past the clip's end, so at most 319 samples (6.6 ms) of the very end of the clip's sound are left out and only when the last frame cannot fit.
- Sync check: copies the converted packets out as a bare stream, decodes it and the original (same filters, mono) and lines them up over a 1536-sample stretch within +-1200 samples at the start and again in the last 4 seconds (when the sound is longer than 9 s); the lag expected is the delay the encoder records (`JOIN_RECORDED_DELAY`: 256 Dolby, 0 DTS) and more than 2 ms from that refuses the join. Silent sound, or sound that does not resemble the original even on one channel (mostly out-of-phase speakers), is reported as not measured instead of refused. A track whose DTS profile is missing is not offered (its kind cannot be told). The Dolby default downmix levels FFmpeg writes when none are given are -4.5 dB centre and -6 dB surround.
- DTS gate: layouts mono, stereo, quad(side), 5.0(side), 5.1(side); up to 48 kHz; dialogue level only -31 dB (the header write is not built: it needs a frame patcher and an independent decoder to prove it); all other labels refuse; night-mode values are the agreed loss. Plain DTS core only as the thing to match.
- Open: DTS header dialogue-level write (stage 3b, owner may prefer to leave it); DTS in MOV/MP4 playback in Apple players not checked.

## 12. Default downmix levels (20 December 2026, D-491)

- FFmpeg's and HandBrake's AC-3 encoders write centre -4.5 dB and surround -6 dB into every 5.1 file (measured). They are encoder defaults, so converting them away (to DTS, PCM or FLAC), or writing them onto a converted track to match such a file, is an agreed loss with id `audio track N: downmix levels (centre -4.5 dB, surround -6 dB) in clip M`. Any other levels (and any downmix preference) are deliberate and still refuse (D-486). Built as `is_default_downmix` and `downmix_difference_is_default` (`src/engine/audio_reencode.py`) and in `join_gate` (`remux_helper.py`); tests `tests/test_join_default_downmix.py`, including a real FFmpeg AC-3 clip joined with a DTS clip.

## 13. Stage 4 as built (20 December 2026, app side)

- Setting `join.audioPreselect` (Settings, Trimming and Joining, "When joined audio must be converted, select first"): `majority` (default, "Match the format of most of the running time"), `flac`, `pcm`. It only chooses which radio is on when the box opens (D-487); the box is always shown. A wanted lossless choice that is not offered falls back to the worker's recommended one. Return approves only the worker's recommended answer.
- The box (`ConversionPrompt`) shows the worker's options as they come (DTS, Dolby, FLAC, PCM, with their detail lines), a "Not offered:" block made from the worker's `Not offered: ...` lines, tooltips, and VoiceOver labels.
- Losses: the box is asked first; the one loss list then holds the join's own losses plus the chosen option's `losses` only (`JoinAudioChoice.lossesToAgree`). Before this the app agreed the losses of every offered option. Known limit: a loss that is both the join's own and one option's (same id and clip) would be left out for a different choice and the worker would refuse it plainly; none is known today.
- Queue: a queued join is checked at add time by the same `checkJoin`, so the agreed ids travel in the saved job; nothing else was needed.
- NOT built (the worker has no support): per-track "Convert this track to" menu (worker takes one `convertAudioTo`); approximate surround upmix and the matrix mark (D-488, stage 5); the pairing-sheet note (waits for b91-pairing-fit).
- NOT verified: the GUI was not launched; the box, the Setting row and the loss list were only type-checked and covered by source-contract tests.


## 14. The longest-clip default, and AAC and ALAC as join targets (21 December 2026, D-492)

Owner answers (20 and 21 December 2026): output formats should also include Dolby Digital, Dolby Digital Plus, AAC, ALAC and FLAC wherever an encoder can make them; the default for mismatched audio stays the output of the longest input; asked which rule, the answer was "the single longest clip's format".

- **Default rule.** `clips_by_longest` (replaces `clips_by_format_coverage`): longest clip first, then lowest number. The recommended option is the match of that clip's format; the lossless plans use the same clip as their reference. The Setting `join.audioPreselect` keeps the stored value `majority` (now worded "Match the format of the longest clip"); FLAC and PCM choices are unchanged.
- **Measured on FFmpeg 9.1 (21 December 2026).** Encoders in the shipped LGPL build: `aac` (native), `alac`, `flac`, `ac3`, `eac3`, `dca`; `libfdk_aac` is Plus-only and never used for joins (D-117, D-333).
  - AAC (native encoder) writes exactly these names: mono, stereo, 2.1, 3.0, 3.0(back), 4.0, quad, 3.1, 4.1, 5.0, 5.1, 7.0, 7.1, 7.1(wide); any other name is silently relabelled (5.0(side) and 5.1(side) become 5.0 and 5.1) or mixed (6.0, 6.1, 7.1(wide-side)); sample rates 7350 to 96000 Hz (not 176.4 or 192 kHz); AAC-LC only.
  - ALAC writes exactly: mono, stereo, 3.0, 4.0, 5.0, 5.1, 6.1(back), 7.1(wide) (every other name is mixed into one of these: 2.1 into stereo, quad into 5.0, 7.1 into 6.1); any sample rate (8 kHz to 192 kHz); 16 bit (`s16p`) or 24 bit (`s32p`).
  - Start-up delay: AAC 1024 samples, RECORDED by the encoder in the file (MKV codec delay, MP4 and MOV edit list), so, like Dolby, nothing is trimmed (`JOIN_ENCODER_DELAY['aac']` = `JOIN_RECORDED_DELAY['aac']` = 1024) and the decoded-sync check (bare ADTS copy) expects exactly that lag. ALAC has none.
  - Sound against its own pictures, converted clip first, middle or last, 3.0, 2.52, 3.04 and 0.5 s long (`tests/test_join_aac_alac_targets.py`): AAC in MKV 0.00 to +0.17 ms, in MP4 and MOV +0.31 to +0.33 ms; ALAC in MKV 0.00 ms. Joined length equals the same clips joined as plain AAC (within 4 ms): AAC joins keep each later clip's start-up sound (2048 samples in MKV, about 2800 in MP4 and MOV), converted or not; that is today's behaviour for AAC joins and the Run Log already says so.
  - Containers: AAC in MKV, MP4 and MOV (each proved). ALAC in MKV only: `can_line_up('alac')` is false (4096-sample packets with a short last one), so MP4 and MOV refuse it exactly as for FLAC; the "Not offered" reason says so.
  - Bit rate for AAC by channels (stated in the Run Log and the box): 1: 96, 2: 192, 3: 256, 4: 320, 5: 384, 6: 448, 7: 512, 8: 576 kbit/s (`JOIN_AAC_BIT_RATES`; FFmpeg's own AAC is plainer than Apple's, so generous). Lossy-to-lossy is named as a second round of compression; lossless sources (FLAC, ALAC, PCM, TrueHD) are not.
- **Setup data a join can continue.** FFmpeg's AAC writes the two plain setup bytes plus a three-byte "no SBR" note (`56 e5 00`), Apple's and others' leave it off, and 5.1(side) is written with a full speaker description (PCE). The join signature now hashes AAC setup data without that note (`aac_setup_hash`; MKVToolNix appends the two forms, measured); ALAC hashes frame length, depth, the three Rice settings, channels and rate but not the largest frame size or average bit rate each encode states (`alac_setup_hash`; mkvmerge appends two ALAC encodes sample for sample, measured). Before offering, a 0.25 s clip is made the way the join makes it and its hash compared (`join_made_setup_hash`, `join_setup_layout`): the layout name that gives the same setup data (the track's own or its side/back twin) is carried as `encode_layout`; if none does, the reason is shown.
- **Labels.** Neither encoder has any Dolby label (dialogue level, Surround, Headphone, EX, downmix levels, details, night mode). ALAC (lossless) lists them as agreed losses (D-489). AAC (lossy) refuses a deliberately set label as DTS does (D-486); the default downmix pair (D-491) and night-mode values are agreed losses. Spatial and object sound is refused for both.
- **Speakers.** AAC and ALAC refuse a conversion that would move sound between speakers (same channel count, different arrangement, other than the side/back twins 5.1, 5.0 and quad): `join_reshuffle_reason`. Channel order is proved by a six-tone clip decoded after the join (`test_each_speaker_keeps_its_own_tone_through_a_conversion_to_aac`).
- **Silence** is never made as AAC or ALAC (`silence_format`).
- NOT built: ALAC in MP4 or MOV; a general "convert every clip to ALAC" lossless choice (ALAC is offered only as the format to match); AAC bit-rate choice by the person; fixing a stale largest-frame size in the first ALAC clip's setup data after a join (informational in every decoder tested here; not checked in Apple's players).

**Round 1 review of 1509ef90 (21 December 2026, two serious faults, fixed; not yet re-reviewed).**
- Fault 1: treating FFmpeg-made AAC (`11 90 56 e5 00`, start-up 1024 samples) as the same as Apple-made AAC (`11 90`, 2112 samples; aac_at, afconvert) made FFmpeg-then-Apple and Dolby-before-Apple joins fail at the end (-0.044 s). Measured with `ffprobe initial_padding`, identical in MKV, MP4 and MOV, stereo and 5.1. Fix: `aac_setup_hash(setup, padding)` appends `:pad<N>`, so the two makers differ again; AAC is then "Not offered" for an Apple-made reference and the lossless choices remain. FFmpeg-vs-FFmpeg (with or without the 3-byte note) still has one signature. Every offered option was joined for FFmpeg/Apple/Dolby in every order, stereo and 5.1, MKV/MP4/MOV, all within 2 ms. Lossless PCM in MP4/MOV for Apple AAC is refused ("gap or overlap") before and after; unchanged.
- Fault 2: the 50 ms end check refused AAC at 16 kHz and below (one frame is 64 ms at 16 kHz). The margin for AAC is now three frames of 1024 samples (384 ms at 8 kHz) while the decoded-sync measure (2 ms) still decides. Real joins at 8000, 11025, 16000, 22050 Hz (MKV, MP4, both orders against FLAC) all within 2 ms.
- Smaller findings filed as tracker issue #668 (equal-length lossless reference order, labelled AAC source for DTS, FFmpeg version text in the 5.1(side) setup data, HE-AAC pairs, items not verified).
- Round 2 (Opus re-check of 538e7075): S1, the start-up length in the setup hash also refused plain joins of one encoder's clips with and without an edit list; now only the offer hash (`join_offer_hash`) carries it and the plain-join check uses the raw hash. S2, the 3-frame allowance applied to the start at every rate and let a 58 or 63 ms shift through at 48 kHz; measured the converted AAC's first packet sits exactly 1024 samples before the source's (-21 ms at 48 kHz, -128 ms at 8 kHz) in every case, so the start is checked against that to 2 ms, the 50 ms edge check stays everywhere else, and only the END gets three frames, only where one frame is over 50 ms (16 kHz and below). A 30 ms shift, which passed before, is refused too.

## 15. Stage 5a as built (21 December 2026, D-488, D-494; engine only, not yet reviewed)

- **Detection.** `join_matrix_kind(movie, track)` (stereo only; Dolby Surround, DTS Lt/Rt, other matrix; `stated` when the sound or the MP4 box says so, not when only a title does) and `join_widened_matrix` (only when the target has more than 2 channels).
- **Gate.** `audio_reencode.join_target_gate(..., widened, speakers)`: a widened track's mark is an agreed loss for every target that cannot carry it (DTS, AAC, ALAC, FLAC, PCM), never a refusal; `matrix_mark_loss` words it by mode. `join_gate(..., speakers)` computes `widened` from the clip's own track, replaces the Dolby "matched file does not carry the mark" text with the same item, and adds a stated-by-box mark that the frame settings do not show. The mark is listed exactly once for every target (Dolby targets too): the Dolby branch adds it only when the stated-mark check has not. Not widened (stereo to stereo) and headphone, spatial kinds are refused exactly as before (D-486).
- **Words.** Loss id `audio track N: dolby surround mark in clip M (a track with more speakers cannot say it)` (the same in both modes; DTS source: `dts lt/rt matrix mark`). Box: bullet suffix, one note per option (`matrix_upmix_note`: label and "estimated, not decoded" when mixing; "not unfolded" when keeping), Run Log line (mixing: label plus "FFmpeg's surround filter estimates the centre, surround and bass channels; it is not a Dolby Pro Logic decoder"; keeping: placed in front left and right, not unfolded). `check_join_clips` returns `matrixStereo` (lines like `b.mkv, audio track 2: Dolby Surround / Pro Logic`) in either mode.
- **Order (D-494).** The lossless options are now FLAC, then PCM. A stand-alone ALAC lossless choice and the per-track menu are stage 7; the Swift speaker question and button text are stage 5b.
- **Measured (FFmpeg 9.1, generated noise):** centre-only Lt/Rt upmixes to L, C, R within 1 dB; surround-only: with SIDE layouts (5.1(side), 5.0(side), quad(side)) the surrounds are 3.0 dB above the fronts and 15 dB below the Lt/Rt (overall 12-13 dB quieter for noise, 4.6 dB for tones); with BACK layouts (5.1, 5.0, quad, the BL/BR pair of 7.1; always for AAC/ALAC targets, often FLAC/PCM) the back channels are about 15 dB ABOVE the fronts (-28 vs -43 dB) and only about 3 dB quieter overall; sound and pictures within 2 ms (`tests/test_join_matrix_upmix.py`, loose limits).


## 17. Stage 5b engine: the per-track "Convert this track to…" menu (21 December 2026, D-487, D-492, D-494; engine only, not yet reviewed; branch `b93-pertrack`)

- **Output track key.** An output audio track is named by its position in clip 1 (`track['index'] + 1`, shown as "audio track N"), so it does not depend on clip lengths. In another clip it is the audio track in the same paired slot (when tracks were paired) with the same language and roles, and it must be the only one (`join_audio_peers`). `join_differing_tracks` lists the tracks whose format is not the same in every clip.
- **Worker filters.** `compare_join_clip(..., only=)` and `plan_lossless_audio(..., only=, alac=)` take the set of reference-clip track numbers to judge; other tracks neither block nor convert (they still claim their own partner). `check_join_clips(..., only=N)` judges one output track and is what each menu is built from.
- **Check result.** `check_join_clips` adds `tracks: [{output, label, clips: [{clip, track, format}], options, notOffered}]` for every differing output track (also when only one differs; the app decides when to show it). Each menu lists the clips' own formats (longest clip first, gated as the whole-join choices, losses with per-clip ids) then lossless ALAC, FLAC, PCM (D-494), titles "DTS 5.1(side) 768 kbit/s, as in clip 2 (the longest)" / "Lossless ALAC"; the longest clip's format is `recommended` (D-492, the Setting is applied by the app). The per-track options' losses are merged into `result['losses']` and `matrixStereo` gains their lines. Whole-join `options` are unchanged apart from the new lossless ALAC choice.
- **Stand-alone ALAC (engine part, built now).** `LOSSLESS_ALAC = -3` (in `LOSSLESS_CHOICES`); `plan_lossless_audio(alac=True)` makes ALAC at 16 or 24 bits in the speaker name ALAC holds (`alac_layout_name`: 5.1(side) is written as 5.1), MKV only (`join_alac_reason`), refuses speaker arrangements ALAC would mix (`join_reshuffle_reason`, the gate) and keeps an existing ALAC track only when it is what a join writes (`join_alac_is_made_form`). It is offered in the whole-join box too, first of the lossless choices. The Swift menu still shows only what the app decodes (stage 7).
- **Job field.** `convertAudioTracks: {"2": 1, "3": -2}` (text keys, clip number or lossless marker). `join_audio_request(job)`: only `convertAudioTo` runs the existing code untouched; only `convertAudioTracks` runs `plan_join_tracks`; both, an empty or unreadable table, a differing track without an answer, an answer for a track that does not differ, or an answer that is not a clip or lossless choice are refused plainly and nothing is saved. Each conversion target carries `reference_path`, the file whose Dolby settings it copies, so two tracks of one clip can follow different clips; `convert_join_audio` uses it. Older steps (MP2-in-MP4 check, Auro detection, space estimate, start choices, FLAC length correction) see `join_audio_sizing`: converting = any answer; lossless (sized as PCM, an upper bound) = any lossless answer.
- **Known limits.** MP4 and MOV outputs cannot hold ALAC or FLAC (offered under "Not offered"). A per-track MP4 join that makes a DTS track alongside other sound tracks can be refused by the existing "sound out of step" check when the DTS track ends earlier than the others (measured); per-track PCM of a 5.1(side) track fails the existing written-layout check exactly as the whole-join PCM choice does today (not new). An unconverted MP2 track in an MP4 per-track join is not caught by the early MP2 refusal (conversion skips it, as the whole-join path does).
- **Tests.** `tests/test_join_per_track.py` (schema, both-fields refusal, menus, ordering, ids, plan refusals, real joins in MKV and MP4 with different targets per track, lossless ALAC/FLAC/PCM per track, old `convertAudioTo` job, whole-join ALAC).

## 16. Stage 5a round 1 fixes (21 December 2026, D-495)

- A stated mark is listed once for every target (the Dolby branch adds it only when the stated-mark check has not). Level figures are per layout family (section 15). D-495: `join_headphone_kind` (binaural, Dolby Headphone, DTS headphone mix, DTS-UHD binaural, other headphone-processed; sound, box or tag, never a name alone) refuses any widening or surround conversion in `join_gate`, both speaker modes, also with the Dolby Surround mark. The surround clips can still be converted down. A lossless stereo-only choice is not an existing option and was not added.

## 18. Stages 7b and 5b app side as built (21 December 2026, D-487, D-488, D-492, D-494; Swift, not yet reviewed, window not launched)

- **Box.** With two or more entries in the check's `tracks` the join box (not the pairing sheet) shows `TrackConversionPrompt`: a heading, then for each track its name, a menu "Convert this track to:" with the worker's answers in the worker's order ("(Recommended)" on its choice), the selected answer's summary and detail under it, and that track's "Not offered" reasons. The Setting `join.audioPreselect` picks each menu's first answer the same way as in the whole-join box. The box scrolls when taller than 60% of the screen's usable height. One differing track, or an older worker, keeps the whole-join box unchanged.
- **Return** approves only while every menu is on its recommended answer (`JoinAudioChoice.returnApproves`); Escape cancels. VoiceOver: each menu is labelled "Convert audio track N · language · layout, to" with the selected answer's text as its help; tooltips carry the detail.
- **Job.** `JoinAudioChoice.jobAnswer`: `convertAudioTracks` with text keys whenever two or more tracks differ (changed in section 20.3; the older `convertAudioTo` only for one track). The queue keeps the job's JSON arguments, so a queued join carries the field with no queue change.
- **Losses.** `lossesToAgree(all:answers:chosen: Set<Int>)`: the answers are the whole-join answers followed by every track's answers; only the chosen answers' losses are agreed and sent as `acceptedLosses`.
- **A track with no answer** (a menu with no options) stops the join with the reasons in the Run Log; nothing is asked.
- **Speaker question (5b).** The worker's `matrixStereo` lines are named with `JoinAudioChoice.matrixNote` (label "Approximate surround upmix (not Dolby Pro Logic)", the estimate, the measured limits, that the mark is a listed loss). The second button keeps the title "Upmix or Downmix": the worker does not say whether every speaker difference is a matrix track, so the planned "Approximate Surround Upmix" button title is not built (needs an engine field; tracker item).
- **Not verified:** the box's layout, wrapping, scrolling, VoiceOver reading, Return in practice and a queued per-track join, because the window cannot be launched here.


## 19. DTS in MP4 and MOV with several sound tracks (21 December 2026; no decision changed, D-485 stands)

- Cause (measured): in an MP4 or MOV join, the lining-up step (`mp4_edits.sound_layout`) needs every sound track that is not AAC to reach the next clip within 1 ms. The DTS made for a join was cut to whole 512-sample frames (`join_dts_end_cut`) and ended about 21 ms before a kept Dolby Digital track of the same clip (63 frames x 1536 = 96768 samples against 95744), so the whole join was refused at the very end, after the conversion.
- Fix: `convert_join_audio` takes the output extension (`container`). For `.mp4`/`.mov`, when a DTS is made beside a kept AC-3, E-AC-3 or DTS track, `join_dts_whole_length` makes the DTS exactly as long as that kept track's stored sound: its packet count times its frame length (packets are counted, not their times added up, because the staged file rounds times to milliseconds). The encoder input is `atrim=start_sample=512`, times moved back, `apad=whole_len=W`, `atrim=end_sample=W` (it replaces the end cut and the 512-sample tail pad). If W is not a multiple of 512 the clip is refused in plain words before FFmpeg runs. MKV, and clips whose only other tracks are AAC, are unchanged. It applies to the clip in any position.
- Narrower refusal: `join_dts_mp4_reason(others, container)` (called from `compare_join_clip` through `join_dts_peers`) refuses DTS in `.mp4`/`.mov` only when another sound track of the clip is converted to anything other than DTS or AAC, or is kept and is not AAC, AC-3, E-AC-3 or DTS. Wording: "In an MP4 or MOV join, DTS can only sit beside Dolby Digital, Dolby Digital Plus, DTS or AAC tracks kept as they are." `plan_join_tracks` also checks each clip's combined plan with every answer known, so the run refuses before converting. (The `.m4v` branch cannot be reached: joins are not saved as .m4v.)
- Measured to work (MP4 and MOV): converted clip first, last and in the middle (3 s DTS, 2 s AC-3, 3 s DTS); beside kept AC-3 and kept E-AC-3; odd lengths; track 2 to DTS and track 3 to Dolby Digital in different clips; a kept original DTS beside a converted one; an end trim; a start and end trim on a keyframe; everything converted; only AAC kept.
- Review fix (per-track menus): a per-track menu judges DTS only on what it knows. Tracks it claims without judging (outside its own track) are left out of `join_dts_peers`, so the track order no longer decides what is offered. Each menu is judged alone, so `join_settle_recommendations` then runs `plan_join_tracks` on the recommended answers and, while they are refused, moves the last DTS recommendation to the next choice that is not DTS: Return never approves a combination the run refuses. The Dolby-settings refusal (`join_refusal_text`) says who states the setting: only the clip (lost), only the matched file (the converted track would be given it), or both with different values.
- Still refused, measured: a kept PCM track beside the DTS (MOV: PCM runs 5 ms past; PCM, MP2 and MP3 frames are not multiples of 512); a DTS conversion plus a Dolby conversion in the same clip with only AAC kept (22 ms).
- Found, to track (no issue made yet): MP4 joins of DTS beside AC-3 originals already fail without any conversion when the frame counts differ (a 2 s clip) or when a later clip has a start trim; a trim ending part way through a Dolby frame (for example 2.5 s) puts the next clip's sound about 4 ms out even with no conversion. A Dolby conversion beside a kept DTS track in a clip that is not last may fail the same way (reasoned, not measured).
- Not verified: playback in a player; no GUI.
- Tests: `tests/test_join_dts_mp4_multitrack.py` (offer, plan, length function, and real MP4/MOV joins).

## 20. MP4 and MOV joins within a drift limit (21 December 2026, D-496; engine and Swift setting, not yet reviewed)

- Why: an MP4/MOV track is one unbroken run, so a track that does not end where its clip's pictures end drifts at each join. Players that play the sound straight through ignore edit lists, so only removing whole packets from the file itself fixes it. The temporary-MKV route was measured and is worse (DTS about 10.7 ms early, MP3 27 ms, a trimmed start 24 ms), so it is not used.
- Algorithm: per track and clip k keep `n_k = floor((target_{k+1} - A_k) / frame + 1/2)` whole packets (at least 1, at most those held; a tie keeps the packet), with `A_k` the kept run so far. The error at each join is at most half a packet and never adds up (DTS 5.3 ms, AAC 10.7, MP2/MP3 12, AC-3/E-AC-3 16, PCM 0.02). Pictures follow the shortest track as before (held at most 0.1 s); under a limit a track that stops early limits the pictures instead of refusing, and the forecast measures what is left. AAC keeps its edit lists.
- Setting: `join.mp4SoundDriftLimitMs` (typed whole number 0 to 100; default 20; 0 = today's exact behaviour; 100 is a hard cap, owner amendment replacing the first plan's 0/10/20/30/40 choices), job field `mp4SoundDriftLimitMs` (missing = 0). Defaults are from ITU-R BT.1359 (about +45 ms early / -125 ms late noticeable) and EBU R37 (+40 / -60 ms), quoted from memory, not checked.
- Code: `mp4_edits.sound_trims`, `dropped_ranges`, `exact_section_starts`, `_without_samples` (rebuilds stsz, stsc, stco/co64; refuses stz2, sbgp, sdtp, stss, ctts), checks in `verify_join_edits` and `_check_sound`; `remux_helper.predict_join_drift` (reads the first and last seconds of each source track) used by `plan_join_tracks`, `check_join_clips` and `run_join_check`; the layout step has the last word.
- Measured by the previous planner's prototype (MP4 and MOV identical): DTS made beside kept AC-3 0/0/0; three clips 0 (the DTS must be exactly as long as the kept Dolby track; rounding up instead puts AC-3 10.67 ms out); kept PCM beside made DTS: DTS -2.67, PCM 0; kept MP3: MP3 -8.0, DTS 0; start trim 0 (last picture held 16 ms); 2 s DTS clip beside AC-3 originals: AC-3 +10.67; four clips: AC-3 at most +10.67 (rounding each clip alone, without carrying the error, reached -32 ms); end trim 2.5 s: 0. Keeping every packet predicted MP3 +16, AC-3 +32.
- Measured on the engine (`tests/test_join_mp4_drift.py`, decode equals forecast within 0.1 ms, MP4 and MOV): kept PCM beside made DTS: DTS 2.67 ms (4 ms of sound left out at the end of clip 1), PCM 0; kept MP3: MP3 8.0; 2 s DTS clip: German AC-3 10.67; four clips: AC-3 10.67; start trim: AC-3 10.69 (the prototype said 0; the engine's lead differs by a fraction); DTS made beside kept AC-3: 0; converted clip in the middle: 0. A 2.4 s end trim was not decoded (the decode check is unreliable there); only the forecast and the layout's own checks apply.
- Found, to track: the Remux tab silently turns a joined MKV with gaps into an MP4 that drifts; the 2.5 s end trim in MKV; AAC edit lists still drift in players that play straight through; centring the errors with the opening edit would halve the worst case.
- Not verified: any player; no GUI.

### 20.1 What to do above the limit (21 December 2026, D-497; engine and Swift, not yet reviewed)

- Setting `join.mp4OverLimit` (refuse / ask, default / keep), job fields `mp4OverLimit` (missing = refuse) and `agreedDrift` (list of ids `sound drift: track N (words): MS ms in clip C`). The agreement is its own list, not a loss kind (the loss kinds are tied to `loss_items.KINDS`); the app follows the loss-agreement pattern (a box before the join, Return not approving).
- Engine: with Ask or Keep the layout works to the hard cap, so `limit` is a `JoinDriftPolicy` (an `int` equal to 100 that also carries the person's limit and the choice); everything in `mp4_edits` is unchanged. `predict_join_drift` lists the drifts above the limit (`items`) and refuses only above 100 ms. The offers carry `drift` per answer, a ready join carries `drift` at the top of the check result, and an answer with drift is never the recommended one. `check_join_sound` refuses un-agreed drift before the export; `judge_written_drift` (after the layout, before the lead-in checks) compares the written file's own drift (`mp4_edits.written_drift`) with the agreed figure (Ask) or the prediction plus 1 ms (Keep), and writes the predicted and measured drift of each track to the Run Log.
- Caps (owner, 21 Dec): early sound never beyond 60 ms (`mp4_edits.EARLY_CAP_MS`), late sound never beyond 100 ms (`HARD_CAP_MS`), whatever the limit, choice or agreement; `cap_breach`/`beyond_cap` in `mp4_edits`, applied in `sound_layout`, `check_join_sound`, `predict_join_drift` and `judge_written_drift`. Plus = late. Tests `CapTests`. Published figures (early about 45 ms, late about 125 ms noticeable) are from memory, not checked.
- Limit 0 with Ask or Keep: any drift above nothing is over the limit (decided from the principles). With Refuse nothing new runs.
- Tests: `tests/test_join_mp4_over_limit.py` (rules, real clips: refuse, ask not agreed, too small a figure, agreed, measured worse than agreed, keep, measured worse than forecast, limit 0; the hard cap on made-up sections), `tests/join_sound_drift_check.swift`.
- Known limits: the "measured" check reads the written file's tables (the same sum the layout's own check does), not a decode; a combination of per-track answers whose drifts together differ from the per-answer figures is judged at the run (refused, nothing saved, if not agreed). "Choose MKV" stops the join with a message; it does not switch the format list for the person. No window was opened, no player tried.

### 20.2 Review fixes: the forecast now equals the layout (21 December 2026; no decision changed; not yet re-reviewed)

- The check-stage forecast (`predict_join_drift`) read different packets from the staging, so it was up to 16 ms out (MP3 priming packet at -23 ms skipped; packets before a trimmed start skipped). `predict_sound_ends` now chooses the packets with the staging's own `section_sound` (same priming count, same "every packet that starts before the end" rule). Made tracks: lead from `JOIN_PREDICT_LEAD` (Dolby -5 ms, AAC -21 ms, as held in the staged MKV), length from the decoded sample count (`predict_decoded_samples`, cached; an untrimmed clip only; a trimmed clip falls back to its stored length). PCM longer than its pictures is forecast at its real length. Forecast, staged facts and decoded file now agree within about 1 ms on the review cases (four clips with a trim, 8 ms; converted tracks 11 ms, not 16). The agreed figure and the layout's both come from `drift_items`, so a forecast cannot be agreed at a different figure.
- Ask each time with two or more differing tracks: each per-track answer now carries the drift of its whole combination (that answer plus the recommended answers of the other tracks, forecast by the same code the run uses): `join_attach_combined_drift`. If the person picks other answers for the other tracks, the run refuses what was not agreed (nothing saved) and the check is made again.
- PCM that loses samples is verified by its bytes (`mp4_edits._same_pcm`), not by FFmpeg's 1024-sample packets.
- Smaller: refusal wording (one "would", no double space), two misplaced comments, the Picker help names the 60 ms early cap, and the typed limit stays as typed until Return or leaving the field (`JoinSoundDrift.typing`, `commit`).
- Tests: `tests/test_join_drift_forecast.py` (real clips), `tests/join_sound_drift_check.swift`.

### 20.3 Third review fixes: agreement tolerance, no wrong forecast, the run asks with the real figures (21 December 2026; no decision changed; not yet re-reviewed)

- **Tolerance (S1).** The figure the person agrees to is whole milliseconds rounded up from the FORECAST; a made (converted) track can come out a sample or two (0.02 ms each) longer in the staged file, which rounded up to the next millisecond and refused the same agreement on every retry (forecast 10.67 ms, agree 11, file 11.02 ms needs 12). A file is now acceptable when its figure is at most the agreed figure plus **1 ms** (`DRIFT_AGREE_TOLERANCE_MS`, `drift_not_agreed`); a track and clip never agreed still count as not agreed at any figure. The caps (early 60 ms, late 100 ms) and the typed-limit rules are not relaxed by it. The Run Log still says the figures predicted and measured. The 1-sample forecast gap itself was not traced further.
- **No wrong figure (S2, S3).** `predict_join_drift` gives NO figure (`unforecast`) when any clip has an end cut (the staging keeps pictures by its own rule: 63 pictures for an end at 2.5 s where the forecast made 62, 11 ms out and sometimes in the wrong direction), or a start cut together with a made sound track (the made track is encoded from the cut section, which the forecast does not decode). A ready join then carries the notice "The sound drift of this join cannot be forecast, because a clip is cut. If it turns out to be more than your limit, you are told before anything is saved." No check refusal, offer or item comes from it; the run decides.
- **The run asks (S2, S3).** With Ask each time, a join whose real layout or finished file is over the limit and not agreed stops with `JoinNeedsAgreement` (a `JoinNotSaved`) and the worker prints `MEEDYA_DRIFT_AGREEMENT=<run token>:<json items>` (the same item shape as the check's drift items, real figures). The app (`startRun`) reads it (`JoinSoundDrift.parseAgreement`, token checked), shows the same box (`approveSoundDrift`; Return = Choose MKV), and on Join anyway runs the join again once with `agreedDrift` set to those ids (`argumentsAgreeing`). A drift past a cap is never turned into a question (plain refusal). A queued join shows the box while the queue waits.
- **Per-track answers (S4).** `JoinAudioChoice.jobAnswer` sends `convertAudioTracks` whenever two or more tracks differ (the whole-join `convertAudioTo` is judged by different rules and refused the recommended DTS-and-Dolby combination); the whole-join form stays for one track.
- **Figures shown (a).** With two or more differing tracks each answer's figures assume the OTHER tracks' recommended answers, so the app shows them only when every track is on its recommended answer, and shows none for any other combination (the run then supplies the real ones). It no longer adds up different answers' figures.
- **Typed limit (b).** What is typed stays as typed (no digits quietly dropped: "12.5" no longer becomes 125, "-5" no longer 5); a whole number is saved on Return, leaving the field or closing Settings (not per keystroke: changed in 20.4); anything else keeps the saved limit and shows "Whole milliseconds only, 0 to 100"; a number above 100 says 100 is used (`JoinSoundDrift.entry`, `commit(_:previous:)`, `wasClamped`).
- Tests: `tests/test_join_drift_agreement.py` (real clips; the one-box answer, the tolerance, trimmed made track asks with real figures, end trim exact join, caps ask nothing, two-track recommended answers per track), `tests/join_sound_drift_check.swift`, `tests/join_audio_choice_check.swift`.
- Not checked: no window launched (the run-time box and rerun, the Settings field behaviour are type-checked only); no player; a trimmed clip's made track is still not forecast; a queued join run unattended waited on the box (resolved in 20.4).

### 20.4 A queued join does not block the queue at the drift question (D-498, 21 December 2026; not yet reviewed)

- **Resolved: the "unattended queue waits" limit of 20.3.** When a join that runs as part of the queue (not one started from the Joining tab and watched) stops at the run-time drift question (`MEEDYA_DRIFT_AGREEMENT=`), `startRun` no longer shows the box. It marks the job "Stopped for review" (the same `StoppedReview` list and `.stoppedForReview` outcome as details to review), keeps the real per-track figures with the job (`StoppedReview.drift`, saved as `SavedReview.drift`), saves nothing and goes on to the next job, so the queue does not wait at the question. The "when the queue finishes" action is still skipped while that job waits for review (D-152, `CompletionAction.swift`). Pure rule: `JoinSoundDrift.holdsForReview(queued:offered:)`.
- **Answering later.** Review… on that row shows the same box (`reviewDrift`): Join anyway puts the job first in the queue with `agreedDrift` set to exactly those figures (the worker still refuses a drift above them and the caps); Choose MKV and Cancel save nothing and leave the row. Nothing is ever agreed automatically. A join the person watches shows the box at once, as before. The caps (60 ms early, 100 ms late) are still plain refusals with no question.
- **Review items #671.** (a) The typed limit is no longer saved per keystroke (so "12" is not left saved on the way to a refused "12.5"): it is saved on Return, on leaving the field and on closing Settings (`JoinSoundDrift.savesWhileTyping` is false). (b) The "cannot be forecast" notice says what the choice does: Ask each time, asked when the join runs (a queued join is stopped for review); Keep with a warning, made with the real drift in the Run Log; Refuse, refused (`UNFORECAST_ENDINGS`).
- Tests: `tests/test_join_queued_drift_review.py` (source wiring and the notice per choice), `tests/join_sound_drift_check.swift`. Not checked: no window launched; the review row and the saved-queue round trip are type-checked and read as source only.


### 20.5 A shorter clip may lose its sound labels when the person agrees (D-515, 22 December 2026; not yet reviewed)

- **What.** A clip strictly shorter than the clip being matched may lose the label-only features (dialogue level, service type, mixing level, room type, copyright mark) its target cannot store, once the person agrees. Refines D-486, which refused every such loss. `reencode.AGREEABLE_LABELS`, `label_values` and `join_target_gate(..., shorter=True)` list each value as a loss; `join_shorter_clips(durations, reference)` decides which clips are shorter (a tie or an unknown length is not shorter); the target dict carries `join_shorter` (not part of any track signature) so the run-time gate and phrases agree with the check.
- **Dolby targets.** `join_copy_label_losses` lists each label the matched file's settings do not hold, replace with a different value, or give to the clip.
- **Agreement reuses the existing flow.** Loss ids read `audio track N: <label and value> label in clip K`; the box, `acceptedLosses` and `agree_to_losses` are unchanged, so no Swift change. The match option's detail names the shorter clips, their seconds and the labels; the Run Log has a per-clip line and the choices block lists "Sound labels agreed to lose".
- **Still blocking.** Marks, deliberate downmix levels or preference, spatial or object sound, speakers, rate, and any label on the reference or a clip as long or longer.
- **Known gap (tracker).** The check measures trimmed lengths and the run measures untrimmed ones (D-492), so a trim could flip "shorter" and the run would refuse with the old wording.
- Tests: `tests/test_join_shorter_clip_labels.py`; updated `test_join_dts_target.py` and `test_join_audio_match.py`. Not checked: no window launched; no Mac player.
