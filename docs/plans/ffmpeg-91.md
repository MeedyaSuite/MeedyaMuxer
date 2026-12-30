# FFmpeg 9.1 and MeedyaMuxer: why ~86 tests fail, what users would see, and what to change

**Closed:** 9.1 supported and tested (D-200, D-201). Left: #363 and #366, both open.

**Status (6 Dec 2026, branch `fix/ffmpeg-91`):** built, not yet reviewed. Step 1 (A1) is D-201; steps 2 and 3 are the test
changes (groups B to G); A7 is #365 (the end trim is written back or said); step 4 and 5 are D-200 (version named, notice,
`MEEDYA_FFMPEG_DIR`). A8 is not fixed: it needs per-section sound edits for AC-3 (issue #366), pinned by a test. A2 (#363),
A6 (#364) are open. The results of the runs on both FFmpeg versions are in #362. The text below is the original analysis,
unchanged.

Analysis date: 6 December 2026. Code analysed: build 71, commit `0769fb5` (extracted with `git archive`, never
edited in the repository). Tracker: #361, #362. Analysis only: no repository file was changed and nothing was
committed. All work was done in `/private/tmp/claude-501/s/905453578315/scratchpad/f91/`.

## 1. The short answer

* **The cause is FFmpeg 9.1, and nothing else on the Mac.** Two FFmpeg builds were compiled from the official
  source tags in the scratch folder, `n9.0.2` and `n9.1`, with the same settings and the same libraries (x265 4.3,
  x264, and so on). The failing modules were run against each. With FFmpeg 9.0.2, every failing module passes
  again (all 12 modules re-run: every one "OK", for example joining: 136 tests OK). With FFmpeg 9.1, they fail as reported. x265 did not change: it is
  4.3, installed on 12 October, before the passing run.
* **No test showed a damaged file being saved because of FFmpeg 9.1.** The app's own checks mostly did their job:
  they refused MKVToolNix's result, the app fell back to its slower FFmpeg route, and in a few cases that route then
  failed or gave a lesser result (lost exact starts, lost regional language tags). Two small changes do get saved
  without any check noticing: a remuxed MP4/MOV with AC-3 sound can gain up to 27 ms of padding sound at its end
  (group A7), and an MP4/MOV join can play up to one packet of padding sound at each join while holding the last
  picture that much longer (group A8). Both come from the standard end-padding form, which files from other
  software can already have on FFmpeg 9.0.2 (both measured: A8 with Apple-encoded AAC, A7 with any MP4 whose AC-3
  track has an end trim).
* **The main cause (most of the failures in the join modules) is not really new.** FFmpeg 9.1's own sound encoders now mark the
  silent padding at the end of a track the standard way, the same way Apple's own encoder always has. The app's
  join check did not accept that way of marking it. This was proved with FFmpeg 9.0.2: two MP4 clips whose sound was
  made by Apple's encoder (`afconvert`) already fail the same check, and with a text subtitle track the join fails
  completely with "ffmpeg exited with status 178". **So users joining files made by Apple software were already
  affected before 9.1.** The test clips made with 9.1 now look like Apple's files, so the tests found it.
* **The rest are tests that relied on old FFmpeg faults** that 9.1 fixed (FFmpeg now reads some chapters, colours
  and edit lists correctly, and the AC-3 encoder no longer drops the end of the sound), plus one new FFmpeg warning
  that a test helper counts as a decoding complaint.
* **Recommendation:** support both FFmpeg 9.0.x and 9.1 (it is feasible: the app fixes are small), record the
  FFmpeg version in the Run Log, show a notice that does not block when the FFmpeg is newer than any tested
  version, and run the tests against both versions. Do not bundle FFmpeg now. That last point is the one owner
  decision (section 8).

### Words used in this document

* **Sound frame**: sound is stored in small pieces called packets; for AAC each holds 1024 sound samples (about
  21 ms at 48,000 samples a second), for AC-3 1536 samples (32 ms).
* **Priming**: a few samples at the start of a track that the decoder needs to warm up and that players must not
  play. **End padding** (FFmpeg calls it "discard padding"): the unused samples in the last packet, because a track
  rarely ends exactly on a whole packet. Players must not play them either.
* **Edit list**: a small table inside MP4 and MOV files that tells players which part of a track to play. It is how
  MP4 says "skip the priming" and "stop before the padding".
* **Stream copy**: copying packets into a new file without re-encoding them.
* **MKVToolNix route / FFmpeg route**: a join is first made with MKVToolNix (`mkvmerge`) and checked packet by
  packet. If the check fails, the app tries again with FFmpeg's stream copy (the "FFmpeg route", slower and with
  fewer features).
* **Exact start**: a section of a join that starts at the exact picture the person chose, not at the nearest
  keyframe, made by re-compressing the first few pictures without loss (D-071).

## 2. What was tested, and the limits

Tested (all in the scratch folder):

1. FFmpeg built from source at tags `n9.0.2` and `n9.1` (`f91/b902`, `f91/b91`), static FFmpeg libraries, linked to
   the installed Homebrew codec libraries. The Homebrew 9.1 build and the source-built 9.1 behave the same on every
   check compared.
2. The failing test modules of `0769fb5` run three ways: with Homebrew FFmpeg 9.1 (reproduces the failures),
   with the built 9.0.2 (all pass), and with Homebrew 9.1 plus a prototype fix of the join check (section 4).
   The app looks for FFmpeg in fixed folders, so the runs used a scratch-only Python start-up file
   (`f91/shim/sitecustomize.py`) that points the app's tool lookup at the chosen build. HOME and TMPDIR were scratch
   folders.
3. Small reproductions with real command lines and the app's own join job: a 2 x 2 x 2 table of
   "FFmpeg that runs the app" x "FFmpeg that made the clips" x "MP4 or MKV clips" (`f91/matrix1.txt`), Apple-encoded
   sound (`afconvert`), forced FFmpeg route, MKV colour reading, AC-3 stream copy, and the macOS copy.
4. The FFmpeg git history between `n9.0.2` and `n9.1` (3,197 commits), filtered to the MP4/MOV, Matroska, ID3,
   demuxer, encoder and command-line code the app uses, and the 9.1 Changelog.

Results of the module runs:

| Module | Homebrew 9.1 | Built 9.0.2 | 9.1 with the prototype join fix |
| --- | --- | --- | --- |
| chapter_pictures_mp3 | 1 fail | OK | (not affected by the fix) |
| exact_sections | 20 fail | OK | 19 fail, all the test helper's warning check (group C) |
| hidden_pictures | 10 fail, 1 error | OK | 10 fail, 1 error (group B: 5, group A7: 6) |
| join_speed | 1 fail | OK | 1 fail (group A6) |
| joining | 19 fail, 1 error | OK (136 tests) | 5 fail (groups B and A8) |
| mp4_edits | 1 fail | OK | (not affected) |
| picture_metadata | 10 fail | OK | (not re-run; all 10 are group C) |
| recompression_mp4 | 8 fail | OK | OK |
| review_197 | 1 fail | OK | OK |
| review_r9a | 1 fail | OK | (not affected) |
| text_subtitles_join | 6 fail | OK | OK |
| write_back_details | 2 fail | OK | OK |

Not tested: the full 1,859-test suite on either version (only the failing modules); a real iPhone recording (the
Apple-encoder case used `afconvert`, Apple's command-line sound encoder); Intel Macs; FFmpeg `ffmpeg-full` (the
README's recommended formula, not installed on this Mac); playback in real players. The prototype fix is a scratch
sketch, not reviewed code.

Two failure texts listed in #362 are **not** FFmpeg 9.1 causes: "The pictures of the section are not at their own
times" and "This file is stored in pieces (fragmented)" are printed by tests that expect them, and they appear the
same number of times in the passing 9.0.2 logs (4 and 13 lines). They are log noise.

## 3. The failure groups

| Group | What changed in FFmpeg 9.1 (commit) | Tests | Kind | Would users notice? | Fix | Size |
| --- | --- | --- | --- | --- | --- | --- |
| A1 | Encoders mark end padding the standard way (`053b2d18fa`, `c31a781412`) | joining (15), recompression_mp4 (8), text_subtitles_join (6), write_back_details (2), review_197 (1), and it masked group C in exact_sections | (c) app check too strict; already wrong for Apple-made files on 9.0.2 | Yes: joins fall back to FFmpeg, lose exact starts, regional language tags, or fail (A2) | Compare the played length of a section's last sound packet | S to M |
| A2 | (consequence of A1) | 6 text_subtitles_join, the "status 178" texts | (c) old gap in the FFmpeg route | Yes: join fails with "ffmpeg exited with status 178" | Fixed by A1; separately make the FFmpeg route handle MP4 text subtitles | M |
| A6 | (same root) MKV clips now end with a "discard padding" mark | join_speed (aud) | (c) | Join slower (FFmpeg route); file still checked | Investigate MKVToolNix's second, unchanged-copy run | S to M |
| A8 | (same root) MP4/MOV join layout counts each section's end padding as sound | joining "ends 4 ms early" (3) | (b) small, real; measured for Apple-made sound on 9.0.2 too | At each join up to one packet (27 ms for AC-3, 21 ms for AAC) of padding is played and the last picture is held that much longer | Use the padding the section facts already hold | M |
| A7 | 9.1 now writes an end trim for AC-3; FFmpeg's stream copy drops it (both versions) | hidden_pictures sound MD5 (6) | (b) small, real | Up to one AC-3 packet (27 ms measured) of padding sound after the end of a remuxed MP4/MOV | App restores the end trim or reports it | M |
| B | AC-3 encoder no longer drops the end of the sound (`b5bfb7716c`) | hidden_pictures UnevenSound (5 of the 11), joining "AAC runs longer" (2) | (a) test clips relied on the old fault | No (9.1 is better) | Make the uneven-length clips on purpose | S to M |
| C | `ffmpeg` warns "Discarding stream metadata ... re-encoded" (`4641be96e5`) | picture_metadata (10), exact_sections (19 once A1 is fixed) | (a) test helper | No: app checks exit codes, not this text | Helper ignores that warning | S |
| D | Empty edit inside a track is skipped, not replayed (`e11ab82858`) | mp4_edits (1) | (a) test relied on old fault | No: the app's own structural check still catches it | Accept either result | S |
| E | ID3v2.4 chapter frames read correctly (`e828b52165`) | chapter_pictures_mp3 (1) | (a) | No | Accept either result | S |
| F | Colour fields restored one by one (`7c2853dfc1`) | review_r9a (1) | (a) | No: 9.1 reports the true HDR transfer of MKVs that state only the matrix | Accept the bitstream value | S |
| G | (consequence of A1) | exact_sections "sound timing of section 1" (6) | (a) test helper | No: sound and pictures stay in step | Fixed by A1; helper should measure from the file's start time | S |

Kinds, as asked: (a) the test expected old FFmpeg behaviour and 9.1's behaviour is valid; (b) a real change in
output a user could notice; (c) the app's code must adapt.

## 4. Group A in detail: end padding, the main cause

**What changed.** Until 9.0.x, FFmpeg's own AAC encoder shortened the last packet of a track to the samples that
should play (for example a final packet of 768 samples). From 9.1 (`053b2d18fa`, then `c31a781412`, which moves this
into the shared encoder queue used by AAC, AC-3/E-AC-3, Apple's AAC encoder through FFmpeg (`aac_at`), LAME MP3,
Opus, Vorbis and others), the last packet keeps its full 1024 samples and carries an "end padding" mark of 256
samples, and the MP4 writer turns that mark into an edit list. This is the standard form; Apple's encoder has always
written files this way. Measured (`f91/rep`):

* 9.0.2-made MP4: last AAC packet 768 samples long, padding 256. 9.1-made MP4: 1024 samples, padding 256.
* Apple `afconvert` MP4 on any FFmpeg: 1024 samples, padding 736 or 928.
* FFmpeg 9.0.2 and 9.1 *read* each file the same way; only the *writer* differs.

**Why joins fail.** For MP4 sources the app first copies each clip to MKV with FFmpeg and then appends with
`mkvmerge`. FFmpeg's MKV keeps "1024 samples, padding 512"; `mkvmerge` rewrites that last packet of each section as
"11 ms, padding 512". Both mean the same 512 samples play. `verify_join_packets` (`src/engine/remux_helper.py`) compares raw
packet durations and allows only the opposite case (a short packet that arrives as a full frame), so it raises
"Joining changed a packet duration in track 2" and the app falls back to the FFmpeg route.

The join matrix (`f91/matrix1.txt`) shows the failure depends only on **who made the clips**: 9.1-made MP4 clips fail
with the app running on 9.0.2 or 9.1; 9.0.2-made clips pass on both. Apple-encoded sound fails on 9.0.2:

* `afconvert` sound in two MP4 clips, app on FFmpeg 9.0.2: "MKVToolNix join could not be verified: Joining
  changed a packet duration in track 2. Trying FFmpeg stream copy." (the FFmpeg route then succeeds).
* The same clips with an MP4 text subtitle track: the FFmpeg route fails, "ffmpeg exited with status 178" with
  "Subtitle codec mov_text ... is not supported". **Status 178 is FFmpeg's error code -78 (on macOS "function not
  implemented", ENOSYS) shown as an unsigned byte: Matroska cannot hold MP4 text subtitles as they are, and the
  FFmpeg route stages clips as MKV.**

**What users see from A1 today (on 9.1, and on 9.0.2 with Apple-made sources):**

* A2: joins of MP4/MOV clips that have text subtitles fail with "status 178".
* Exact starts are lost: a section that starts with re-compressed pictures may not go through the FFmpeg route,
  so the app re-makes the join from keyframes and reports "the exact start was checked and FAILED ... starts 12
  frame(s) early". The person gets repeated pictures at the join instead of the exact start they chose.
* Regional language tags (such as en-GB) are lost, because the FFmpeg route does not write them (write_back_details).
* Joins are slower (two full passes).
* review_197: with the up-front chapter check switched off (only the test does that), the FFmpeg route saved a join
  that MKVToolNix would have refused for its chapters, because the chapter problem was never reached. Low risk in
  real use because the up-front check exists, but worth an issue.

**Prototype fix, tested.** In a scratch copy (`f91/codefix2/src/remux_helper.py`, marked `SCRATCH PROTOTYPE`), the
check accepts a section's last sound packet when the source and the join agree on the padding and one stores the
whole frame while the other stores only the part that plays. With Homebrew 9.1 this made recompression_mp4,
review_197, text_subtitles_join and write_back_details pass, and reduced exact_sections to group C only. **Joining
results with the fix: see section 4a.**

**Recommended real fix (S to M).** In `verify_join_packets`, compare *played length* rather than stored duration for
sound: played = duration minus padding when the packet is stored as a whole frame, otherwise the duration. Apply the
same rule to the section spans used by the overlap check. Keep every other comparison (content hash, order, timing,
priming) unchanged. Tests: add MP4 clips made with the 9.1 form (or edit the stts table of a fixture to the whole-frame
form), Apple `afconvert` sound, and keep the existing short-last-packet cases, so both forms are tested on any FFmpeg.

**A2 fix (M).** The FFmpeg route should not try to put MP4 text subtitles into an MKV staging file. Either stage
them as SRT text (the MKVToolNix route already turns them into subrip for MKV), or refuse with a clear message
before starting. Separate issue.

**A6 (join_speed "aud", S to M investigation).** With MKV clips made by 9.1, MKVToolNix's second run "told to copy
packets unchanged" (D-093, used after it removed access unit delimiters) keeps the whole-frame form and places the
next section 21 ms earlier against it, so the next section's start-up sound overlaps the previous section's last
sound by about 10 ms. The overlap check refuses it and the FFmpeg route makes the join. The check is right to refuse;
what is unknown is whether MKVToolNix can be asked to place the sections differently. Measured spans (seconds):
section 1 sound ends 3.9993, section 2 sound starts 3.989. Separate issue.

**A7 (M): AC-3 end trim lost by remux.** FFmpeg's MP4 writer uses the end padding mark only when it knows the
packet length (`frame_size`), which stream copy gives for AAC but not for AC-3. Tested on both versions: copying a
9.1-made AC-3 MP4 (192,000 samples) gives 193,280 samples (1,280 samples, 27 ms, of padding played at the end); AAC
is kept exactly. 9.0.2's AC-3 files had no end trim, so it did not show. Real files with AC-3 end trims from other
software are affected on both versions. The app's remux check does not catch it (the test's decoder MD5 does).
Fix: in the remux check, compare each sound track's played sample count with the source; where only the end trim
was lost, write it back with the app's own edit-list writer (`mp4_edits`), otherwise report it. Also worth an FFmpeg
bug report.

**A8 (M): MP4/MOV joins count end padding as sound.** The layout of an MP4 or MOV join (`src/engine/mp4_edits.py`,
`sound_positions` and `place_sound`) measures each section's sound as "packets x frame length" and ignores the end
padding that `section_facts` already records. With 9.1's AC-3 (126 packets, 1,280 samples of padding) a 4.000 s
section is counted as 4.032 s, so the join holds the last picture "for up to 28 ms while its sound ends" and plays the
padding, where 9.0.2 clips gave "ends 4 ms early" (D-064). Sound and pictures stay in step inside each section; the
cost is up to one packet of padding sound (normally near-silent) and a slightly longer last picture at each join.
Measured on FFmpeg 9.0.2 with Apple-encoded AAC (`afconvert`) joined to MP4: "stays on screen for up to 54 ms",
of which 19 ms is the first clip's end padding (928 samples) and 44 ms the second clip's start-up samples (2,112),
which the design already holds for (D-060). So the padding part is not new to 9.1. Fix: end each section's sound at its played end
(packets x frame minus padding) when placing the sound edits, then re-check D-064's wording on both versions.

### 4a. Joining module with the prototype fix

With Homebrew 9.1 and the prototype, `test_joining` went from 19 failures and 1 error to 5 failures, all explained:
2 are group B ("In this join the AAC sound track runs longer than the others" is no longer said, because the AC-3
track is now the right length) and 3 are group A8 (the D-064 "ends 4 ms early" wording). The 14 other failures and
the error (whole-clip joins into every output, subtitles and chapters, fallbacks re-making the join, the copied
messages export check, the changed-end-padding check) were all the join check of A1.

The prototype also changes the overlap check's span (it ends a whole-frame packet at its played end); the joining
run above used the version without that change, and the join_speed "aud" case still fails with it (A6).

## 5. The other groups in detail

**B. AC-3 encoder end of sound (`b5bfb7716c`, "drain the buffered samples at the end of encoding").** FFmpeg 9.0.2's
AC-3 and E-AC-3 encoders dropped the last part of the sound: four seconds of input became 3.9947 s (125 packets).
9.1 writes 126 packets with an end trim: exactly 4.000 s. Several tests built "AAC runs longer than the other sound
track" clips by accident from that fault, so the join no longer needs per-track edit lists, the UnevenSoundTests
set-up finds no "uneven" track (`not enough values to unpack`), and "In this join the AAC sound track runs longer
than the others" is no longer said. (The changed D-064 "ends 4 ms early" wording is group A8, not B.)
Users gain: AC-3 the app makes is now the right length. Fix the tests by making the uneven lengths on purpose
(`sound_seconds`, or trimming one track). The macOS-copy test also changed for the same reason: with equal-length
tracks, Apple's own copy shortens the AAC track by 32 samples (0.7 ms) at the very end. Negligible.

**C. New warning (`4641be96e5`).** When `ffmpeg` re-encodes, it now removes tags that describe the old encoding
(MKVToolNix statistics such as BPS and DURATION, iTunes gapless and loudness tags, encoder names) and prints a
warning for each. It also always drops the source's MP4 brand tags when copying metadata. The test helper
`decoding_complaints` (`tests/test_exact_sections.py`) decodes to the null output at warning level and expects no
output, so it fails. The app itself is not affected: its own decode checks use error level and exit codes
(`src/engine/remux_helper.py` null decodes, `src/engine/lossless.py`). Fix: ignore lines matching that warning (or add
`-map_metadata -1`, accepted by both versions). Note for later: when the app converts sound with 9.1, those tags are
no longer carried to the converted track; no test depends on that today.

**D. Empty edit inside a track (`e11ab82858`).** FFmpeg 9.0.x wrongly replayed the start of a track where an MP4
edit list has a gap. The test "an empty edit inside the sound is caught by what FFmpeg plays" used that fault to
prove the app's second safety net. On 9.1 the first safety net (the app's own reading of the edit list, "A sound
track has an empty edit inside it") still raises; only the FFmpeg-playback check no longer sees the gap, because
FFmpeg now plays it correctly. Fix: keep the structural assertion; accept either result for the second.

**E. MP3 chapter frames (`e828b52165`, "honor the tag version in CHAP frame sizes").** FFmpeg 9.1 reads version 2.4
ID3 chapter frames with pictures, which 9.0.2 could not. The test asserts "FFmpeg reads none of it". Accept either.
D-128 (write such tags as version 2.3) stays right: 9.0.x and other readers still need it; only the note in
`src/engine/chapter_sound.py` about 9.0.2 should say "9.0.x and earlier".

**F. Colour (`7c2853dfc1`).** An MKV that states only its colour matrix used to make FFmpeg 9.0.x report the
transfer and primaries as "unknown", even though the HEVC picture data states PQ (smpte2084) and BT.2020. 9.1 reports
the true values. The file is unchanged (MKVToolNix shows no Colour element in either). The test's "before" assumption
fails; the MP4 written is the same. Accept the bitstream value.

**G. "sound timing of section 1" (21.333 ms).** Only on the FFmpeg route, which starts the whole joined MKV 21 ms
later (sound and pictures move together: sync is kept). The test compares raw packet times with picture times that
`ffmpeg` has already shifted by the file's start time. Proved on 9.0.2 by forcing the FFmpeg route: the same 21 ms
"failure". Fixed in practice by A1; the helper should subtract the file's start time.

**Checked and found harmless:** no `ffmpeg` option, filter, bitstream filter or muxer the app uses was removed
(`-thread_queue_size` as an input option and the `asf_o` demuxer were removed; the app uses neither). The AAC encoder
options the tests use are unchanged; its default method is now "nmr". Apple's AAC encoder through FFmpeg now writes
far more accurate lengths (1.01 s test: 9.0.2 gave 49,152 samples in MP4 and 50,112 in MKV; 9.1 gave 48,736 and the
exact 48,480).

**Fragile places to watch** (they pass on 9.1 today but depend on FFmpeg's exact output): the expected boxes of
FFmpeg's chapter track (`src/engine/chapter_mp4.py`, "read from FFmpeg 9.0.2's output"), and the list of the only damage
messages FFmpeg may print while copying a transport stream (`src/engine/plain_copy.py`, "measured, FFmpeg 9.0.2").

## 6. The plan, in order

| Step | Work | Files | Size | Who (tier) |
| --- | --- | --- | --- | --- |
| 1 | A1: played-length comparison in `verify_join_packets`, including spans; tests with both packet forms and Apple-encoded sound | `src/engine/remux_helper.py`, `tests/test_joining.py`, `tests/media_fixtures.py` | S to M | Sonnet builds; Opus reviews |
| 2 | Test helpers and expectations: C (warning filter), D, E, F, G (start time) | `tests/test_exact_sections.py`, `tests/test_mp4_edits.py`, `tests/test_chapter_pictures_mp3.py`, `tests/test_review_r9a.py` | S | Haiku or Sonnet; Opus reviews |
| 2b | A8: place MP4/MOV join sound by played length (padding excluded); D-064 wording on both versions | `src/engine/mp4_edits.py`, `src/engine/remux_helper.py`, `tests/test_joining.py`, `tests/test_mp4_edits.py` | M | Sonnet builds; Opus reviews |
| 2c | A7: the remux check compares each sound track's played sample count with the source and writes back a lost AC-3 end trim with `mp4_edits` (or refuses with the reason) | `src/engine/remux_helper.py`, `src/engine/mp4_edits.py`, `tests/test_hidden_pictures.py` | M | Opus plans; Sonnet builds; Opus reviews |
| 3 | B: make uneven sound lengths on purpose | `tests/test_hidden_pictures.py`, `tests/test_joining.py` | S to M | Sonnet; Opus reviews |
| 4 | FFmpeg version in the Run Log and in Set Up Tools; a supported override (for example `MEEDYA_FFMPEG_DIR`) so tests can run against a second FFmpeg without the scratch shim; a list of tested versions | `src/engine/remux_helper.py`, `src/engine/media_analysis.py`, `src/engine/recording_details.py`, README | S | Sonnet; Opus reviews |
| 5 | Non-blocking notice when FFmpeg is newer than the newest tested version | worker and app text | S to M | Sonnet; Opus reviews |
| 6 | Run the failing modules, then the full suite, on 9.1 and on a pinned 9.0.2 build | central Cache for the 9.0.2 build | S | Sonnet runs; Opus checks results |
| 7 | Separate issues: A2 (MP4 text subtitles in the FFmpeg route), A6 (MKVToolNix unchanged-copy placement), review_197 (chapter check on the FFmpeg route), FFmpeg route loses regional language tags, option 3 of section 8 (bundling) for later, FFmpeg upstream report for A7 | tracker | M each | Opus plans each |

Steps 1 to 3 should make every listed test pass on both versions except join_speed's "aud" case, which stays failing
on 9.1 until A6 is understood (the join itself still succeeds through FFmpeg); that is the one test to tie to the A6
issue. Steps 1, 2b, 2c, 4 and 5 are what users need. Expected effect of step 1 alone was measured (section 4a); steps
2 to 3 are judged from the failure texts and were not run. The FFmpeg 9.0.2 build
used here can be re-made from `f91/build.sh` (needs only the FFmpeg source tag and Homebrew's codec libraries).

## 7. Supporting both versions: feasible

Every fix above accepts both 9.0.x and 9.1 behaviour; none needs a version switch in the app's logic. The only
version-specific facts are test expectations about old FFmpeg faults, which should accept either result. A second
test pass against a pinned 9.0.2 build keeps both supported.

## 8. The owner decision

**Background.** MeedyaMuxer does almost all its work with the FFmpeg the person installs themselves through Homebrew
(Homebrew is the common Mac tool for installing such programs). The app ships its own copy of MKVToolNix (D-059), and
local builds carry a small FFmpeg only for FDK AAC, which the release does not include (D-117). Homebrew updates FFmpeg
whenever the person runs `brew upgrade`, so the version can change at any time without the app knowing. FFmpeg
released 9.1 in late November; this Mac received it on 6 December. Today's analysis shows that the app's checks caught
almost every 9.1 difference without saving a damaged file (the exceptions are two cases of up to about 30 ms of
padding sound, A7 and A8), but some jobs became slower, lost exact starts or failed.

**Question: should the app keep using the FFmpeg the person installs, or ship its own tested copy of FFmpeg inside
the app?**

1. **Keep using the installed FFmpeg, support 9.0.x and 9.1 and later, and say which version is in use.** The Run
   Log names the FFmpeg version; when it is newer than any tested version, the app shows a notice ("FFmpeg 9.2 has not
   been tested with this version of MeedyaMuxer; every job is still checked, and a job that fails its checks is not
   saved") and carries on. Effect on people: nothing to install beyond today; after an FFmpeg update, most things keep
   working, and anything that changed shows up as a refused or slower job, not a damaged file. Effort: small
   (sections 6, steps 1 to 6). Ongoing: test each new FFmpeg release when it appears.
2. **Keep using the installed FFmpeg but refuse to run with an untested version.** Effect: after every Homebrew
   update the app stops working until a new app release, or the person must downgrade FFmpeg, which Homebrew makes
   hard. Safest on paper, but people would meet it often (FFmpeg makes several releases a year).
3. **Ship a tested FFmpeg inside the app, as is done for MKVToolNix.** Effect: the same FFmpeg for everyone, no
   Homebrew needed for it. Costs: the app grows by roughly 60 to 80 MB (the two programs are about 22 MB each when
   built here, plus codec libraries such as x265); a build with x264/x265 falls under the GPL (the GNU General
   Public Licence, a free-software licence that requires the source code to be offered with every copy), so each
   release must offer FFmpeg's source code, as already done for MKVToolNix; the app takes over FFmpeg security fixes; every copy must be signed
   and notarised. The MeedyaSuite/FFmpeg-complete project is not ready to supply it: its own status says draft, no
   9.0.2 build tested, no x265 recipe, no releases. Effort: large. Note that the MKVToolNix rule (use the person's
   copy if it is newer) would choose Homebrew's 9.1 anyway unless the rule for FFmpeg differs.

**Recommendation: option 1 now**, with an issue to reconsider option 3 when FFmpeg-complete can produce a signed,
tested macOS build. Option 1 follows the owner's principles of flexible, sensible behaviour (never stop people
working without a real reason, and keep the checks as the safety net). No FDK question arises: D-117 is unaffected
because the release would still carry no FDK AAC, whichever option is chosen.

Settled from the owner's principles without a question (to be recorded with the decision): support both versions
rather than pin one; the version notice informs and never blocks; tests must not depend on FFmpeg faults.

## 9. Evidence files (scratch)

* `f91/r91_*.log` (Homebrew 9.1), `f91/r902_*.log` (built 9.0.2), `f91/rfix91_*.log` (9.1 with the prototype fix)
* `f91/matrix1.txt` (join matrix), `f91/rep/` (reproduction files), `f91/dbg_*.py` (reproduction scripts)
* `f91/codefix2/src/remux_helper.py` (prototype, marked `SCRATCH PROTOTYPE`; it also holds one `SCRATCH DEBUG` print)
* `f91/build.sh`, `f91/b902/bin`, `f91/b91/bin` (the two FFmpeg builds); `f91/ffgit` (FFmpeg history, blobless clone)
