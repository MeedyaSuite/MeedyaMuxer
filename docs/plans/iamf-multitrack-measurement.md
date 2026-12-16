# IAMF: several IAMF tracks in one MP4 (measurement for build 85 package P7, issue #561)

Date measured: 13 December 2026. Tool versions: FFmpeg 9.1 (`/opt/homebrew/bin/ffmpeg`, libavformat 63.16.100), the bundled
reference decoder `iamfdec` (libiamf 2.0.1, from `build/tool-builds/iamfdec-out`), macOS (afinfo, AVFoundation, afplay).
Nothing in the product was changed. All test files were made in the scratch folder; `/_ENCODES` and `/Applications` were
not touched.

## Question

Can FFmpeg write ONE MP4 that holds the picture, the normal sound tracks, and two or more separate IAMF tracks, each with its
own language, placed after the normal tracks and never the default (D-356, D-387 point 3)?

## Answer in one line

No. FFmpeg 9.1 writes at most ONE IAMF track per MP4, and that one track can hold at most TWO audio elements. Any number of
mix presentations is allowed in it. The language tag belongs to the whole track, not to each language.

## How it was tested

Test movie: 6 seconds, a test picture, and three normal tracks made from generated sound: ALAC 5.1 English (default), AAC
stereo English "commentary", ALAC 5.1 French. Each 5.1 channel carries a different tone. The IAMF form copied the way
`src/engine/iamf_create.py` builds the "movie form" (`iamf_arguments`: pan filters, one substream per pair or single channel,
`-disposition:N 0`, `-stream_group` for the audio element and the mix presentation, `-streamid`), with the movie's tracks
copied first and the IAMF streams last. Only the group ids, parameter ids and the `stg=` index were made different for each
extra track, because the code today hard-codes id 1 and 2.

One thing to know about the test source: an ALAC 5.1 track is reported by FFmpeg as layout `5.1` (back surrounds `BL`/`BR`),
not `5.1(side)`. The first run used the side names and the surround pair came out silent. That is the existing rename
step in `classify_track`, not a fault; the numbers below use the renames.

## Results

### (a) Does FFmpeg write it, and what do the tracks look like?

| Case | Result |
|---|---|
| 1 IAMF track (English 5.1, FLAC) after the normal tracks | Written, no error. |
| 2 IAMF tracks as 2 audio elements + 2 mixes (English 5.1 FLAC + French 5.1 FLAC) | Written, no error, but it is ONE IAMF track holding both. 5 tracks in all (picture, 3 normal, 1 IAMF). |
| 2 audio elements, one 5.1 FLAC and one stereo Opus | Written, one IAMF track (but see (c): wrong sound). |
| 2 audio elements, 5.1 Opus + stereo Opus | Written, one IAMF track, decodes correctly. |
| 3 audio elements (English, commentary, French) | FAILED. Exact error: `There must be >= 1 and <= 2 IAMF_AUDIO_ELEMENT and at least one IAMF_MIX_PRESENTATION stream groups to write a IMAF track` then `Could not write header (incorrect codec parameters ?): Invalid argument`, nothing written. Same error for `.mov`. |

- Track order and default flags: the picture and the three normal tracks come first, in their own order; the IAMF streams
  come last. The IAMF streams have `disposition default=0`. The normal English track keeps `default=1`.
- Each IAMF substream shows in ffprobe as its own stream (a 5.1 element is 4 streams: stereo, stereo, mono, mono), but in the
  file they are all samples of the single `iamf` track (parsed with a small box reader: 5 `trak` boxes, one with sample entry
  `iamf`).
- Language: the single IAMF track gets ONE language in its media header. With English then French streams it came out `fra`
  (the last stream's tag); with English and English it came out `eng`. There is no per-element language in the track header.
  The audio element and mix presentation carry only free-text annotations (for example `en-us=English main`).

### (b) Does ffprobe read each as a separate stream group?

Yes. For the two-element file ffprobe lists two `IAMF Audio Element` groups (ids 1 and 3) and two `IAMF Mix Presentation`
groups (ids 2 and 4), each tying to its own streams, with the annotation text and the loudness values. A third mix
presentation that uses both elements together also reads back. So the groups are separate, but they live in ONE track.

### (c) Does the bundled `iamfdec` decode each?

The decoder reads only the first sound track of an MP4 (already known, see `extract_command`), so each movie was first copied
to an IAMF-only temporary file with the groups written again, and the decoder was told which mix to play with its `-mp <id>`
option.

| File | Mix | Result |
|---|---|---|
| English 5.1 FLAC + French 5.1 FLAC | English (id 2) | Bit for bit equal to the source, all 6 channels (the compare was capped at 165 dB). |
| same | French (id 4) | Bit for bit equal, all 6 channels. |
| English 5.1 Opus + commentary stereo Opus | id 2 | 6 channels, 36 to 52 dB signal-to-error (normal for Opus at these rates). |
| same | id 4, stereo output | 42 and 46 dB. |
| English 5.1 FLAC + commentary stereo Opus (mixed codecs) | id 2 | WRONG: 287 688 samples instead of 288 000 (312 short) and signal-to-error of -6 to +4 dB, i.e. garbage. The commentary (Opus) decoded fine. |

So two elements in one track work only when both use the same codec. A FLAC element next to an Opus element is mis-decoded
by libiamf (the Opus start-delay is applied to the whole file). Not tested further whether it is libiamf or FFmpeg's header.

### (d) Does macOS read the file and still play the normal sound?

- AVFoundation (a small Swift program): the file opens, `isPlayable` and `isReadable` are true. It lists only the picture
  and the three normal tracks. The IAMF track is not listed at all, with no error. All three normal sound tracks decode to
  288 000 samples each, same as the control movie without IAMF. The English track is the enabled one. The language menu shows
  the same three choices as before. The AVPlayer "play" check was not conclusive (the item status stayed at "unknown" in a
  headless script), so actual playback through the player is NOT verified.
- `afinfo`: prints `Fail: AudioFileSetProperty kAudioFilePropertyUseAudioTrack failed` and reports "Num Tracks: 4" (the control
  movie says 3 and prints no failure), but still lists the three normal tracks correctly. This message is new with IAMF in
  the file and harmless so far.
- `afplay -t 2` on the file exits 0.
- Not tested: QuickTime Player, Apple TV app, an Eclipsa-capable player.

### (e) Dialogue-anchored loudness

- FFmpeg has the options on each `layout=` entry of a mix presentation: `integrated_loudness`, `digital_peak`, `true_peak`,
  `dialog_anchored_loudness` and `album_anchored_loudness` (name is `dialog_`, not `dialogue_`). Values are in dB, read
  back by ffprobe as 1/256 dB steps.
- Written and read back: `dialog_anchored_loudness=-27` is stored as `-6912/256`; `-27.5` as `-7040/256`; the album one
  works the same. A file with it decodes with `iamfdec` (all 6 channels intact). The decoder does not print loudness, so the
  stored field was checked with ffprobe only.
- Defaults when nothing is given: integrated loudness `0` (that is 0 LKFS), digital peak `0` dB, true peak `0` dB, written
  as real values, not left out. The two anchored fields read back as `0/1` when not given, and an explicit 0 looks the same
  as "absent", so the file cannot tell them apart in ffprobe.
- The app's existing mix text (`integrated_loudness=`, `digital_peak=`, `true_peak=`) is unchanged by adding the anchored
  field; it is one more `:dialog_anchored_loudness=<dB>` on each layout. This part of P7 can be built on its own.
- Not tested: whether a real dialnorm value converts to the anchored field by the same number (Dolby dialnorm is a level
  of the dialogue, which is what "dialogue-anchored" means, but no source was converted and no player reads it yet).

### (f) A mix presentation per language inside ONE IAMF track

Works, with limits. One track with two audio elements and several mix presentations was written and read back by ffprobe
(English mix, French mix, and a third mix that plays both elements together with a -6 dB gain on the second). Both single
mixes decode bit for bit (FLAC) as in (c). The limits: at most two audio elements per track, one codec for all of them, and
one language tag for the track. The usual "shared bed plus one dialogue element per language" shape needs 1 + N elements, so
it fits only one language besides the bed. Not tested: the decoder on the third (combined) mix.

## What this means for P7

1. "One IAMF track per language and track type" (D-387 point 3) cannot be built on FFmpeg 9.1 as written: the MP4 writer
   refuses more than two audio elements and merges every group into a single IAMF track.
2. What FFmpeg can do today: one IAMF track, up to two audio elements of one codec, any number of mixes, one track language.
   That covers "English main + French main" in the same codec but not three tracks, and not a stereo commentary by itself,
   because `classify_track` refuses a plain stereo track ("an IAMF copy would add nothing").
3. Separate tracks would need our own MP4 writer for the IAMF track, or another muxer; that is a larger piece of work and
   was not tried here.
4. The loudness part (e) is independent and works now.

Recommendation: do not build separate tracks in build 85, and do not build the "one track, several mixes" form either; it
adds a two-element limit, a single-codec limit and one track language, and the result would not match D-387. Move the
multi-track design to build 86 with a decision on the writer. Build only the dialogue-anchored loudness copy (e) in build 85,
if the owner wants it, as it needs no change to the track layout.

Test files (scratch, not kept in the repository): `/private/tmp/claude-501/s/905453578315/scratchpad/m/`.

Terminal line: this is a point-in-time measurement for build 85 package P7 (issue #561), not a plan; it is superseded by
whatever P7 or build 86 decides.
