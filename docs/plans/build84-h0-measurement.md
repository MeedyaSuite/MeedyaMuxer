# Build 84, P8 (H0): IAMF sound as an extra track inside the MP4 movie. Measurement

**Closed:** point-in-time measurement; the feature shipped in build 84.

Date: 12 December 2026. Branch `b84-p8` (from `origin/wip`). Issue #345. Not yet reviewed. No app code was changed.
Everything was measured on generated test media in a scratch folder (3 seconds of H.264 test picture, 6-channel 5.1 sine
tones in 24-bit PCM). Nothing was run against any user media, and the installed app was only run, never changed.
Tools: FFmpeg 9.1 (`/opt/homebrew/bin/ffmpeg`), the app's own `iamf_create.py` (`build_command`, `verify_file`), the bundled
`iamfdec` (libiamf 2.0.1, `build/tool-builds/iamfdec-out/iamfdec`), the installed `AppleDecodeCheck`, and a throwaway
AVFoundation probe built in the scratch folder.

## Result in one table

| # | Question | Result |
|---|----------|--------|
| 1 | FFmpeg 9.1 writes one MP4 with video + AC-3 5.1 + AAC + the IAMF group | PASS |
| 2 | ffprobe lists every stream and both IAMF groups | PASS |
| 3 | AVFoundation (what QuickTime uses) opens the file, plays the video and the normal sound; the IAMF track does not make it refuse the file | PASS |
| 4 | Reference decoder decodes the IAMF part, and `verify_file` passes | PASS WITH CONDITIONS (fails as laid out; passes with two small, measured changes; see below) |
| 5 | The app's own MP4 boxes survive | PARTLY tested (what and what not is listed below) |

## 1. FFmpeg writes the combined file: PASS

The command is `iamf_create.build_command` with three changes: the video and two normal sound tracks are mapped first, so
the audio element's `st=` numbers move from `st=0..3` to `st=3..6`; the sound codecs are given per stream (`-c:a:N`) instead
of one `-c:a`; and `-streamid` becomes `3:0 4:1 5:2 6:3` (output position : substream id).

```
ffmpeg -v error -nostdin -y -i src.mkv \
  -filter_complex '[0:1]pan=stereo|c0=FL|c1=FR[s0];[0:1]pan=stereo|c0=SL|c1=SR[s1];[0:1]pan=mono|c0=FC[s2];[0:1]pan=mono|c0=LFE[s3]' \
  -map 0:v:0 -map 0:1 -map 0:1 -map '[s0]' -map '[s1]' -map '[s2]' -map '[s3]' \
  -c:v copy -c:a:0 ac3 -b:a:0 640k -c:a:1 aac -b:a:1 192k -ac:a:1 2 \
  -c:a:2 pcm_s24le -c:a:3 pcm_s24le -c:a:4 pcm_s24le -c:a:5 pcm_s24le \
  -stream_group 'type=iamf_audio_element:id=1:st=3:st=4:st=5:st=6:audio_element_type=channel,layer=ch_layout=5.1(side)' \
  -stream_group 'type=iamf_mix_presentation:id=2:stg=0:annotations=en-us=Test 5.1,submix=parameter_id=100:parameter_rate=48000:default_mix_gain=0.0|element=stg=0:parameter_id=101:parameter_rate=48000:default_mix_gain=0.0:annotations=en-us=Bed|layout=sound_system=stereo:integrated_loudness=-20.00:digital_peak=-6.00:true_peak=-6.00|layout=sound_system=5.1(side):integrated_loudness=-20.00:digital_peak=-6.00:true_peak=-6.00' \
  -streamid 3:0 -streamid 4:1 -streamid 5:2 -streamid 6:3 \
  -map_metadata 0 -map_chapters 0 -movflags +faststart combined.mp4
```

Exit code 0, no messages. File 3.19 MB. Control: the same plain IAMF-only file (the app's current `build_command`) was written the
same session and passes `verify_file` with and without the decoder. The file holds four `trak` boxes (video, ac-3, mp4a and ONE `iamf`
track that carries the four substreams).

## 2. ffprobe: PASS

```
ffprobe -v error -show_streams -show_stream_groups -of json combined.mp4
0 video h264 | 1 audio ac3 6ch 5.1(side) default=1 | 2 audio aac 2ch default=0
3,4 pcm_s24le 2ch | 5,6 pcm_s24le 1ch   (all default=0)
GROUP 0 IAMF Audio Element    streams [3,4,5,6]  layer FL+FR+SL+SR+FC+LFE
GROUP 1 IAMF Mix Presentation streams [3,4,5,6]
```

`iamf_create.structure_problems(movie, plan)` on this file returns no problems. The IAMF streams are last and not default, as the
plan wants, with no extra flags needed in this case (the first audio track, the AC-3, got default).

## 3. AVFoundation / AppleDecodeCheck: PASS

A scratch Swift probe (`AVURLAsset`, then `isPlayable`, `tracks`, and an `AVAssetReader` per track):

```
combined.mp4:  isPlayable=true isReadable=true duration=3.0
  track 1 vide avc1  isDecodable=true  read 72 pictures
  track 2 soun ac-3  isDecodable=true  read 143360 samples
  track 3 soun aac   isDecodable=true  read 143360 samples
```

The IAMF track is simply not listed by AVFoundation (it is ignored), and the file as a whole is NOT refused. So a player that cannot
use the IAMF track still plays the movie and the normal sound. For contrast, the separate IAMF-only file (`base_IAMF.mp4`) reports
`isPlayable=false`, which is expected because it has nothing AVFoundation can play. The installed
`AppleDecodeCheck combined.mp4 0 3` prints the same three picture fingerprints as the plain video.

Limit: this is AVFoundation, the engine under QuickTime Player, Finder preview and Safari, measured here on macOS 27. Real QuickTime
Player was not opened (no screen use in this task). The plan already lists "the IAMF file in QuickTime" as an owner check.
A side note: picture times read 0.042000 instead of 0.041667 because the test source was an MKV (millisecond clock); a plain video
copy gives 0.041667, so this is not caused by IAMF.

## 4. Reference decoder and verify_file: PASS WITH CONDITIONS

Two measured faults, both in how the file is laid out or read, neither in the IAMF data itself.

a) `iamfdec` run directly on the combined file (IAMF as the LAST audio track) fails:
```
audio track 0, sample count 0.   (ac-3)     audio track 1, sample count 0.   (aac)
audio track 2, sample count 35.  (iamf)     MP4 file does not have audio track.   ===== Get 0 samples
```
Exit code 0 and a 44-byte WAV. The app's `reference_problems` would call this "wrote no sound" and fail the job. It uses only the FIRST audio
track. Measured ways round it:
- With the IAMF written as the FIRST audio track (`iamffirst.mp4`), `iamfdec` decodes the whole file: "Get 143360 samples", and the WAV is byte-identical to the decode of the separate IAMF file. But then the IAMF is track 1, which conflicts with the plan's "last and not default" (the default flag could be set by hand with `-disposition`; not tested).
- Or keep the IAMF last and check a temporary IAMF-only copy: `ffmpeg -i combined.mp4 -map 0:3 -map 0:4 -map 0:5 -map 0:6 -c copy` plus the same two `-stream_group` arguments and `-streamid 0:0 ... 3:3`. `iamfdec` decodes it ("Get 143360 samples") and the WAV is byte-identical to the separate file's decode. Limit: the copy's group data is restated by us, so the real file's group data is only checked by `structure_problems` (ffprobe). (Plain `-c copy` with `-map 0:g:N` or `-map 0:3..6` loses the groups; the decoder then finds no audio track.)

b) `iamf_create.verify_file` run unchanged on the combined file fails with "FL and FR read back differently ..." for every substream (and the same for `iamffirst.mp4`), because it hashes `0:{number}` (substream N is assumed to be stream N). Structure checks pass. Measured fix: with the offset added (`0:{number + 3}`) all four substreams hash identically to the source channels (exact match). So H1 must pass the first IAMF stream index into `verify_file`, `lossy_problem` and `structure_problems` use.

On the strict reading of the plan ("if any of the first four fails, H moves to build 85") item 4 fails as the file is laid out today, but both causes have a measured fix of a few lines each.

## 5. The app's own MP4 additions

Tested:
- `mp4_audio_boxes.audio_entries(combined.mp4)` reads all three sound tracks, including `iamf` (readable, no dec3/SA3D/udts, as expected).
- `mp4_edits` (the edit-list writer): `plan_join_edits` accepts the file when the IAMF track is given as a sound track (codec `iamf`, 35 packets of 4096 samples); `write_join_edits` wrote `edited.mp4` using hand-made one-section data. The result: ffprobe still shows all 7 streams and both IAMF groups, AVFoundation still opens it and reads video + AC-3 + AAC, and the picture and sound lengths are 3.000 s. The IAMF track was given an edit like the others (media length 2.986625 s). Limit: the sections were hand-made, not from the real join job, and `verify_join_edits` was not run. If a join job later adds the IAMF sound, the join's own sound-packet counting must learn the single `iamf` track (35 packets, not 4 substreams).
- Default flags: AC-3 default, AAC and all IAMF streams not default (no extra flags needed in this layout).

NOT tested (no real inputs; would need the full job path and a real source): the `tagc` stereo/2D markers, HDR boxes (Dolby Vision, HDR10+), chapters and picture tracks. These sit in the video and chapter tracks, which this change does not touch; but nothing here proves they survive. The worker's predicted track list (the plan's "IAMF last and not default") was not run end to end because `remux_helper` was not changed. A test that runs the real worker on a generated source is part of H1.

## Recommendation

FFmpeg, ffprobe and AVFoundation all pass with no surprises; a player that ignores IAMF still plays everything else. The two
failures in item 4 are small and measured (an index offset in `verify_file`; the decoder either reading an extracted IAMF-only copy
or the IAMF written first). My recommendation is to BUILD H1 NOW with these as required design points: (1) `verify_file` and
`structure_problems` take the first IAMF stream number; (2) the reference decoder is run on an extracted IAMF-only temporary copy
(keeps the plan's "IAMF last, not default" layout, costs extra disk space the check already budgets for); (3) a worker test on
a generated source covers the track list, `verify_file` and `AppleDecodeCheck`. If the owner prefers to hold to the plan's strict
wording ("any of the first four fails, move to build 85"), item 4 is the reason; that choice is for the owner.
