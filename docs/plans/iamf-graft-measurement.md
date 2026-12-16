# IAMF: adding a second IAMF track to a finished movie with our own MP4 code (measurement for build 86 package P6, issue #561)

Date measured: 14 December 2026. Nothing in the product was changed (`src/` is untouched). All test files and the throwaway scripts
were made in a scratch folder outside the repository; `/_ENCODES` and `/Applications` were not touched. Test sound and pictures
were generated (FFmpeg `sine` and `testsrc`), no real film was used.

Tools: FFmpeg and ffprobe 9.1 (`/opt/homebrew/bin`), the bundled reference decoder `iamfdec` (libiamf 2.0.1, from
`build/tool-builds/iamfdec-out`), MediaInfo 26.10, macOS 27.2.1 (`afinfo`, `afplay`, AVFoundation through a small Swift program).

## Question

The earlier measurement (`docs/plans/iamf-multitrack-measurement.md`, decision D-393) found that FFmpeg 9.1 cannot write one IAMF
track per language: it writes at most one IAMF track per MP4 and merges every IAMF group into it. Since D-397 our own MP4 code
(`src/engine/chapter_mp4.py` with `src/engine/mp4_edits.py` and the box helpers in `src/engine/library_metadata.py`) already adds whole new tracks to a
finished movie. Can the same method add ("graft") a SECOND IAMF track, made by FFmpeg in its own small file, so that the movie
has one IAMF track per language? And do the tools that read the file cope?

## Answer in one line

Yes, with one catch. The graft works and reads correctly everywhere that was tested, with the IAMF sound of both languages
decoding bit for bit, but the second track's internal numbers (its "substream" numbers) must differ from the first track's. The
app's code writes the same numbers into every IAMF file it makes, so a real writer must choose them. Two parts of the app's own
IAMF check would also need changing before it could check a second track.

## What was tried

Test movie (6 seconds, made by `ffmpeg`): a test picture, then three ordinary sound tracks made from generated tones (a different
tone on every channel): ALAC 5.1 English (default), AAC stereo English (commentary), ALAC 5.1 French.

1. English IAMF movie: the app's own `iamf_create.build_command(..., movie_tracks=[0,1,2,3])`, the "IAMF inside the movie" form
   (FLAC, 5.1, picture and the three normal tracks copied first, the IAMF streams last and not default, fast start). Also a copy
   without fast start (the movie index at the end of the file).
2. French IAMF-only file: the same function without `movie_tracks` (FLAC, 5.1, source track 3), in four versions:
   - A. exactly what the app writes today (group numbers 1 and 2, parameter numbers 100 and 101, substream numbers 0 to 3);
   - B. new group numbers (3 and 4) and parameter numbers (102 and 103), same substream numbers 0 to 3;
   - C. everything new: as B plus substream numbers 4 to 7 (`-streamid 0:4` to `3:7`);
   - D. only new substream numbers 4 to 7, group and parameter numbers as today.
   (The numbers were changed by editing the command's arguments in the throwaway script; the app's code was not changed.)
3. The graft, a throwaway script (never in `src/`) that uses `library_metadata.atoms`, `box` and `encode_boxes` and
   `mp4_edits.widen_chunk_offsets` and `move_chunk_offsets`:
   - takes the one `trak` of the French file and gives it the next free track number (6; the movie header's "next track ID" goes
     to 7), the same track flags and alternate group as the English IAMF track (so: not enabled by default, in the same alternate
     group as the other sound tracks, D-356), media language `fra`, and edit and length figures converted from the French file's
     own clock (48 000 per second) to the movie's clock (1 536 000 per second);
   - appends the French sound data as a NEW `mdat` box at the end of the file (fast start) or just before the movie index (index at
     the end), and points the new track's chunk table at it; nothing in the old media data is touched;
   - rebuilds the movie index: the old tracks' chunk offsets are moved by the index's growth (fast start: 894 bytes), the new track
     is added after the last track. A 64-bit chunk table (`co64`) for the new track was tested too.
4. Measurements, below.

Cases in the table: `g_front` (fast start, donor C), `g_back` (index at end, donor C), `g_front_co64` (donor C, `co64` table),
`g_substreamsame` (donor B), `g_all_same` (donor A), `g_subonly` (donor D).

## Results

### (a) Does ffprobe list two IAMF tracks, each with its own audio element and mix presentation?

Yes, for `g_front`, `g_back` and `g_front_co64`: 12 streams (picture, 3 normal sound, 4 IAMF streams for English, 4 for French),
two "IAMF Audio Element" groups (ids 1 and 3) and two "IAMF Mix Presentation" groups (ids 2 and 4), each tied to its own four
streams, and each of the 8 IAMF streams reads 71 packets (the same count as in the source files).

What must differ between the two tracks:

| Version of the French file | ffprobe groups | Packets per IAMF stream | Reference decoder, French track |
|---|---|---|---|
| C (all numbers new) | two clean pairs, ids 1/2 and 3/4 | 71 each | bit for bit, all 6 channels |
| D (new substream numbers only, same group numbers) | groups listed twice with ids 1/2; the second mix presentation is listed against the FIRST track's streams | 71 each | bit for bit, all 6 channels |
| B (new group numbers, SAME substream numbers 0 to 3) | two clean pairs | English streams 142, French streams none | FAILS: English track decodes to different sound; French track "wrote no sound" |
| A (exactly what the app writes today) | duplicate ids | English streams 142, French streams none | FAILS the same way |

So the SUBSTREAM numbers are what matters for the sound: FFmpeg's reader sorts every IAMF packet in the file into streams by that
number, so two tracks that both use 0 to 3 are read as one track with twice the packets. The group numbers matter only for a clean
listing (ids repeated across tracks make ffprobe's list misleading). The app today writes substream numbers `0..3` always
(`-streamid {first+n}:{n}` in `iamf_arguments`) and group numbers 1/2 and parameter numbers 100/101 always, so a real writer must
choose different numbers for each extra track.

### (b) Can FFmpeg copy each IAMF track out on its own?

Yes. The app's own `extract_command` (the copy-out the check uses, `first` = 4 for English and 8 for French) wrote a valid
IAMF-only file for each track, with 71 packets per stream, for `g_front` and `g_back`.

### (c) Does the bundled `iamfdec` decode each copied-out track bit for bit?

Yes. The app's own `reference_problems` (decode with `iamfdec` to a 24-bit WAV, hash every channel against the source channel of
the same name) returned no problems for the English track against source track 1 and for the French track against source track 3:
all 6 channels bit for bit, for both the fast-start and the index-at-end file, and for the `co64` file. As a control, the same
French track checked against the English source differs on all 6 channels, so the check does tell the languages apart.

### (d) macOS and other readers

| Reader | Result |
|---|---|
| AVFoundation (Swift program) | Opens, `isPlayable` and `isReadable` true. Lists only the picture and the three normal sound tracks (the IAMF tracks are not listed at all, with no error), exactly as for the control movie with ONE IAMF track. The three normal tracks decode to 287 744, 288 000 and 287 744 samples, same as the control. The language menu has the same three options as the control (English, English, French). A player-item "play" check stayed at "status unknown" in this headless program, for the control too, so playback through a player is NOT verified. |
| `afinfo` | Prints `Fail: AudioFileSetProperty kAudioFilePropertyUseAudioTrack failed`, as it already does for the control movie with one IAMF track. Lists the same three normal tracks; "Num Tracks" says 5 (control: 4), so it counts each IAMF track but does not list it. |
| `afplay -t 2` | Exit 0 for the fast-start and the index-at-end file. |
| MediaInfo 26.10 | Lists both IAMF tracks as audio, format IAMF, codec `iamf-fLaC`, default No, alternate group 1; the French one shows language French (the English one has none, because the app writes none today). Container brand list contains `iamf`. |
| ffprobe | Reads all of it, but shows no language tag for any IAMF stream (the track language lives in the track header, MediaInfo reads it, ffprobe's stream tags do not). |
| FFmpeg full decode (`-map 0 -f null`) | No errors for all 12 streams. |

Normal tracks and picture after the graft: decoded hashes of the three normal sound tracks and the picture packets are identical
to the source file's, for both layouts.

### (e) Can the app's own IAMF check (`verify_file` in `src/engine/iamf_create.py`) check the second track?

Not as written. Run on the grafted movie with `first=4` or `first=8` it refuses with "the file holds 2 audio elements and 2 mix
presentations instead of one of each". To see what else it needs, the function was run with ffprobe's group list narrowed to the
one track's own groups (a test-only change made in the script):

- the French track (`first=8`) then passes completely (structure, every channel's hash, and the reference decoder);
- the English track (`first=4`) still fails with "an ordinary sound track comes after the IAMF sound", because the function
  treats every audio stream after the first IAMF stream as ordinary sound, and the second IAMF track's streams are such streams.

So the check needs two changes: choose the audio element and mix presentation that belong to the track being checked (by group
number or by the streams it lists), and ignore other IAMF streams when asking "does an ordinary track come after". The copy-out
for the decoder already works for any track. With a wrong substream arrangement (versions A and B above) the hash step fails
loudly, so the check would catch that mistake too ("FL and FR read back differently from the original").

### (f) The index at the front (fast start) and at the back

Both worked, with identical results in (a) to (d). Fast start needs the old tracks' chunk offsets moved by the index's growth
(894 bytes here) and leaves the new media data at the very end of the file, after the old media data; the file is then no longer
"optimized" for streaming in `afinfo`'s words (it says "not optimized" for every track; the control said "optimized"). With the
index at the end the new data goes just before the index and no offsets move.

### (g) Other findings

- A 64-bit chunk table (`co64`) for the new track works and reads the same. Not tested: a real file over 4 GB (the old tracks'
  tables would need `widen_chunk_offsets`, which was used but not exercised past 4 GB).
- Order with chapters. A grafted file can take chapters afterwards: our own `chapter_mp4.write_chapters` on the grafted movie wrote
  two chapters, ffprobe read them back, both IAMF tracks still decoded bit for bit (the chapter track becomes the last stream).
  The other order also works (chapters first, then graft), but then the chapter track sits between the two IAMF tracks, so the
  French track's streams start at number 9, not 8. A real writer must find each IAMF track's streams from the file, not assume a
  position. The D-397 order (FFmpeg, then chapters, then the check) with the graft placed before the chapter step keeps the position
  predictable.
- Any later FFmpeg remux of the grafted movie destroys the IAMF structure: `ffmpeg -map 0 -c copy` wrote the 8 IAMF streams as
  8 plain FLAC tracks with no IAMF boxes or groups. So the graft must be the very last step that changes the media, as the chapter
  writer already is, and nothing may run the finished file through FFmpeg again to make a new file.
- Language and default flag: the new track's language comes from the new track's own media header (`fra` here), and it is not the
  default (flags copied from the English IAMF track, alternate group the same as the other sound tracks).

## What was NOT tested

- QuickTime Player, the Apple TV app, Eclipsa or any other IAMF-capable player or TV. No real playback of IAMF sound.
- Players that read the file with another reader (VLC, mpv, Plex, Jellyfin, a hardware player).
- More than two IAMF tracks (three or more languages); an IAMF track in Opus or in a different codec from the first; stereo or
  other layouts; tracks that need parameter blocks that change over time.
- Source files with a different movie clock, a fragmented MP4, or a file over 4 GB.
- A real film; a movie that already carries other extra track types (pictures, subtitles) beyond the chapter test above.
- Production code. The graft was done by a throwaway script that is not in the repository, and its edge cases (damaged files,
  disk space, an existing IAMF track in a different position, free-space checks, a safe rewrite that never loses the original) were
  not designed.

## What this means for decision D-402

D-402 (build 86) says per-language IAMF tracks are not built in build 86 and that this measurement decides whether build 87 builds
them. The measurement is positive on every point that was tested: our own MP4 code CAN add a second IAMF track taken from a
separate FFmpeg-made file, and the app's own reference-decoder check CAN confirm each track bit for bit once it is pointed at the
right track. Whether to go ahead is a product decision for the owner (it needs a new decision that refines D-393), not something
this note decides.

## Recommendation

If the owner wants one IAMF track per language, build 87 can plan a real "add IAMF track" writer from these facts. The measured
conditions are:

1. Make each language's IAMF track as its own small IAMF-only file with FFmpeg (as now), with a different group, parameter AND
   substream number set per track (for example language `k` uses substream numbers `4k..4k+3`, groups `2k+1` and `2k+2`).
   The substream numbers are the one that breaks the sound if they repeat.
2. Graft the extra tracks into the finished movie as one of the last steps, with our own writer: new track number, same flags and
   alternate group as the first IAMF track, the language in the media header, times converted to the movie clock, new media data in a
   new `mdat`, index rebuilt. Nothing after it may rewrite the file through FFmpeg.
3. Change the app's IAMF check so it checks each IAMF track by its own groups and streams and ignores other IAMF tracks, and run
   the reference decoder per track (the copy-out already supports that).
4. Find IAMF tracks from the finished file (sample entry `iamf`), never by a fixed stream position, because chapters and other extra
   tracks move them.
5. Before it ships, test it on real players (QuickTime Player, the Apple TV app, an Eclipsa-capable device) and on a file larger
   than 4 GB. This is not covered here.

Until the owner decides, issue #561 stays open with this note linked, and nothing in the product changes.

## Reproduction

The scripts are in `/private/tmp/claude-501/s/905453578315/scratchpad/p6/` (scratch, not kept in the repository): `setup.py`
(source movie), `make.py` (English movie and French IAMF-only files), `graft.py` (the graft), `measure2.py` (checks (a) to (e)),
`dump.py` (box listing), `probe.swift` (AVFoundation). The large test files were deleted after the run; the scripts regenerate
them.

Terminal line: this is a point-in-time measurement for build 86 package P6 (issue #561), not a plan; it is superseded by whatever
the owner decides about per-language IAMF tracks and by any build 87 plan that uses it.
