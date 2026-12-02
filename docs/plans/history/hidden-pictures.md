# Files that hide pictures: remux and join (#151): design

Status: P09b (section 2) built 1 December 2026; its review found #160, #162 and #163, fixed since (not yet reviewed); see "As built (P09b)" and "As built (after review)" at the end. P13a to P13c (section 3) are not built. Designed on Opus from commit `c9ef89a`. Issue #151 (release blocker), with #152 for context. Applies D-038, D-040, D-042, D-044, D-050, D-060, D-065. The owner answered section 4 (D-067: exact starts stay on); the rules of section 5 are recorded as D-068.

**Words used here.**

- **Hidden pictures.** An MP4 or MOV file can store pictures that players are told to skip. They are stored because the pictures that are shown need them to be decoded. The instruction to skip is the file's **edit list**: a short table that says which stretches of the stored video are played, and where.
- **Single-edit file.** The edit list plays one stretch and hides pictures only before it (or after it). QuickTime Player's Trim, Photos and FFmpeg's `-ss … -c copy` all write such files.
- **Several-edit file.** The edit list plays two or more stretches. The app's own joins with hidden lead-ins (D-065) are such files: one stretch per section, with the lead-in pictures between them hidden.
- **Remux.** Copying the tracks into another container (MP4, MOV, MKV) without re-encoding.
- **Graft.** Copy the video and sound unchanged with FFmpeg while ignoring the edit list, then write the source's own edit list into the copy.

---

## 1. What was measured (generated media only)

Tools: FFmpeg 9.0.2, MKVToolNix 103.0, GPAC 26.07, macOS 27.2.1, AVFoundation (via `tools/applecheck.swift`). The worker was driven from the extracted copy as the tests drive it (`run_join_job`, `remux`). Clips came from `tests/media_fixtures.make_clip` (320×180, 4 s, keyframe every second, burst sound). "Shown" means the pictures a decoder presents (FFmpeg `framemd5`, or AVFoundation's reader). The measuring scripts were temporary and are not kept.

### 1.1 Sources used

| Source | How made | Kind | Stored / shown pictures |
|---|---|---|---|
| A | The app's lead-in join, H.264 30 fps no B-frames, MP4; sections 2 and 3 start 11 pictures after a keyframe | several-edit (3 edits) | 240 / 218 |
| A' | The same with HEVC 23.976 fps into MOV | several-edit (3 edits) | 192 / 170 |
| B | `ffmpeg -ss 1.4 -i clip.mp4 -c copy` | single-edit | 90 / 78 |
| C | AVFoundation passthrough export of 1.4–3.6 s (what QuickTime Player's Trim does), MOV and MP4 | single-edit | 78 / 66 |
| D | C and B made from clips **with** B-frames (H.264 and HEVC) | single-edit | 80/66, 59/53, 72/62 |

FFmpeg reads a several-edit file with the keyframe of each later section listed **twice** and the hidden pictures given times that run backwards (A: 242 packets listed for 240 stored). That is why the app thinks such a file has B-frames (`exact_starts.reordered_pictures`) and why its packet checks fail.

### 1.2 What the app does with them today

| Action | A / A' (app's own lead-in joins) | B, C (trimmed elsewhere) |
|---|---|---|
| Remux to MOV or MP4 | **Wrong, passes its checks.** All 240 stored pictures plus each later section's keyframe a second time: AVFoundation shows **242 instead of 218** (194 instead of 170 for A'), the extra ones 0.06 ms each at each join. FFmpeg shows 220. | Right: 78/78 and 66/66 in both FFmpeg and AVFoundation. |
| Remux to MKV | **Wrong, passes.** All 242 written; FFmpeg decodes them all. | **Wrong, passes.** The hidden pictures are written without times and FFmpeg decodes all 90 (B) and 78 (C): every hidden picture is shown. |
| Join, whole clip | Fails: "Joining changed timing or sync in lead-h264.mp4, track 1" (as clip 1 or clip 2, A and A'). | Fails with a misleading reason ("leaves a gap", or notice I "Choose MKV, which keeps it in step") — **except B as clip 2 into MKV: saved with 210 pictures, 12 of them hidden in the source. Silently wrong.** |
| Join, trimmed | Notice K wrongly ("H.264 with B-frames"), then fails: "Preparing the clip changed timing or sync in track 1". | B: fails ("gap"). C into MP4: saved. Times are counted from the first **stored** picture (a hidden one), 0.4 s before the first picture players show, in the worker and the trim player alike. A start typed as a time (D-011) therefore lands 0.4 s early, and a start inside the hidden stretch showed 9 hidden pictures. |

Other tools, for the owner's background: MKVToolNix copies every stored picture into MKV (A: 240 shown; C: 78 shown). GPAC's MP4Box keeps the edit list (218 and 66: right). FFmpeg's copy into MP4 or MOV is right for single-edit files and wrong for several-edit files (above). So **every tool that copies into MKV shows hidden pictures, whoever made the file**; several-edit files are also mishandled by FFmpeg copies into MP4 and MOV.

Sound-only outputs (audio exports) are not affected: FFmpeg's copy of B's sound into M4A and MKA decodes identically to the source.

### 1.3 Options measured

| Option | Result |
|---|---|
| **Graft, into MP4 and MOV** (`-ignore_editlist 1` on the input, copy every track, then write the source's edit lists onto the copy's tracks after checking that every sample time is the same) | **Exact in every case tried**: A, A', B, C and the three B-frame sources of D, each into MOV and MP4 (14 files). The pictures FFmpeg shows and their times, and the pictures AVFoundation shows and their times, are identical to the source's; FFmpeg's decoded sound is identical (checked for A, A', B, C). Hidden pictures stay hidden. |
| **Matroska "invisible" flag** on the hidden pictures (the format's own way to say "decode but do not show") | **Ignored by FFmpeg 9.0.2**: all 242 pictures of A's MKV are shown, none marked to skip. mpv, IINA, Plex and Kodi read MKV through FFmpeg. VLC was not measured (it would need playing). Rejected. |
| Matroska ordered chapters (play only some time ranges) | Not measured. FFmpeg does not implement them, and skipping a range would also skip the sound under it, which in these files plays on through the hidden stretch. Rejected. |
| Matroska negative times (hide pictures before the start only) | FFmpeg's MKV copy of B wrote the hidden pictures without times and decoded all of them. Not a way to hide pictures. |
| **Lossless re-compression** (HEVC only, exact-starts 4.3; P10/P11) | Not re-measured here; E4, E8 and E15 show it exact in FFmpeg, VLC, mpv and AVFoundation. It is the only way to make an MKV from a file that hides HEVC pictures. H.264 cannot be re-compressed so that common players decode it (E10). It needs P10's functions. |

---

## 2. Before this release: package P09b (smallest right fix)

Goal: the app never writes a file that shows pictures its source hid, and never refuses with a misleading reason. Where it cannot yet do the job properly, it says so plainly and saves nothing.

### 2.1 One test of "hides pictures", from the file's index only

New in `src/mp4_edits.py`, beside `_edits` (which today drops each edit's speed):

- `edit_entries(track)`: `[(duration, media_time, rate)]`, reading the third field of each `elst` entry (16.16 fixed point; version 0 and 1).
- `hidden_pictures(path)`: for an ISO media file (MP4, M4V, MOV, 3GP, 3G2), returns for each video track `{'track': stream index, 'hidden': n, 'stretches': k, 'speed_change': bool}`.
  - A picture is hidden when its display interval (from `sample_times`, which already folds in `ctts`) overlaps no non-empty edit's media range. Count in the media's own ticks as exact fractions.
  - `stretches` = the number of non-empty edits. `speed_change` = any edit whose rate is not 1.
  - No edit list, or one edit that covers every picture (the usual B-frame offset and AAC start-up skip), gives `hidden = 0`. Sound tracks are not judged: FFmpeg already handles their single start skip correctly (1.2).
  - Reads only the movie index: no packet scan, no decode, so it adds no time on long files (#67, #152 point 5).
  - A fragmented file (`moof` boxes, empty sample tables) with an edit list that is not one whole-file edit counts as hiding pictures, because the app cannot tell.
- `hides_pictures(path)`: true when any video track has `hidden > 0`, or `stretches > 1`, or `speed_change`.

The same function serves P13a–P13c later, and MeedyaPlayer and MeedyaConverter can copy it for D-042.

### 2.2 Remux (`remux` in `src/remux_helper.py`; `plain_copy.py` for 3GP and 3G2)

Rule R1 — **MKV output from a source that hides pictures: refuse before anything is written** (notice M1):

> "*name* keeps *n* pictures hidden, which players skip (an edit list, left by an earlier cut: an exact start made by this app, or a trim in QuickTime Player, Photos or another app). MKV cannot hide pictures in a way players follow, so they would be shown. Choose MP4 or MOV, which keep them hidden."

Rule R2 — **MP4 or MOV output (including Replace original): graft.**
- Add `-ignore_editlist 1` before the source's `-i` only (not before later inputs such as reviewed SRT files), when `hides_pictures(source)`.
- Straight after FFmpeg writes `partial` (before `track_dates`, stereo, `audio_start_edits`, covers, fallbacks and recording details), call a new `mp4_edits.carry_edits(source, partial, sources_of_tracks)`. `sources_of_tracks` maps each written track to the source stream it copies (from `planned`; chapter, cover and sidecar tracks map to nothing and get no edits). For each mapped track it:
  1. checks that the copy's sample times equal the source's, in seconds (a constant shift of the whole track is allowed and folded into the media times);
  2. converts each edit to the copy's clocks **exactly** (refuse if a duration or media time would need rounding);
  3. writes the source's edits, rate included, replacing whatever edit FFmpeg wrote. FFmpeg writes the index at the end of the file, so the new index is written in place (truncate at the old `moov`, append the new one); no second copy of the file is needed. If the index is not at the end, use `new_index` as `write_join_edits` does.
- Skip `audio_start_edits` for such sources: the carried edits already hold the sound's start.
- **Scope before release:** only plain copies. If the job converts or adds anything that is computed from decoded sound or pictures (AAC, ALAC or FLAC companions or replacements, matrix companions, HDR conversions, CEA caption embedding, text conversion of SRT or ASS), refuse before work (notice M2): "*name* keeps *n* pictures hidden. Converting or adding tracks in such a file is not supported yet; remux it without conversions, or convert it first in another app." Track selection, track order, names, languages, metadata, chapters and covers stay available.
- `speed_change` (slow-motion files): not measured. Before release, carry only edits at normal speed; if any edit has another speed, refuse with M2's first sentence and "it plays some parts at a different speed, which this app cannot copy yet". See issue 4 in section 5.

Rule R3 — **a new check on every MP4 or MOV remux output** (in the verification block after "Checking track offsets, chapters and compressed packets…"), whatever the source:
- `hidden_pictures(output)` has, for each video track, the same `hidden`, `stretches` and edits (in seconds) as the source; an MKV source must give `hidden = 0`.
- For a grafted file, the stored samples of every copied track are identical to the source's (sizes and SHA-256, read with `mp4_edits._packets(..., ignore_edits=True)` on both).
- This is the check that would have caught #151: today's checks read both files through FFmpeg's edit-list handling, which lists the same doubled and hidden packets in both, so they agree.

### 2.3 Join (`read_join_inputs` in `src/remux_helper.py`; it serves both `run_join_check` and `run_join_job`)

Rule J1 — **any clip that hides pictures is refused, whole or trimmed, for every output** (notice M3), before any cutting:

> "Clip *N* (*name*) keeps *n* pictures hidden at *k* place(s), which players skip (an edit list, left by an earlier cut: an exact start made by this app, or a trim in QuickTime Player, Photos or another app). Joining cannot use such a file yet: the hidden pictures would come back. Join the original clips instead. To keep this file as it is in another container, remux it to MP4 or MOV."

Why refuse all of them, including trims of single-edit files that sometimes come out right: every measured case today either fails with a misleading reason, is silently wrong, or counts times from a hidden picture (1.2). Refusing loses nothing that works correctly, and P13b gives single-edit files proper support.

Because the refusal is in `read_join_inputs`, the Joining tab shows it as soon as the join check runs, and the false notice K for several-edit files never appears (the check stops first). No Swift change is needed for P09b.

### 2.4 What the user is told after a join with hidden lead-ins (D-065 stands unless the owner says otherwise)

Add one line to the completion message and the Run Log when any section hid pictures: "This file hides *n* lead-in pictures so that each section starts on the frame you chose. Apple's players and FFmpeg-based players skip them; VLC may show one at a join. This app cannot yet use this file in another join or remux it to MKV, and tools that copy into MKV (such as MKVToolNix) show the hidden pictures. Keep the original clips if you may want to join again."

### 2.5 Acceptance tests (P09b)

All generated; `tests/test_mp4_edits.py`, `tests/test_joining.py`, `tests/test_container_faults.py`. Fixtures: A (from `LeadInTests`' join), B (`ffmpeg -ss`), C (an AVFoundation passthrough trim: a few lines of Swift built like `apple_check.tool()`, or skip C when `swiftc` is missing), D (B and C from B-frame clips), and a plain FFmpeg clip with B-frames.

1. `hidden_pictures`: A → 22 hidden, 3 stretches; A' → 22, 3; B → 12, 1; C → 12, 1; plain B-frame clip and an AAC-only start skip → 0; a hand-made edit with rate 0.5 → `speed_change`.
2. Remux of A, A', B, C and D to MOV and MP4, and Replace original for one MOV and one MP4: FFmpeg's shown pictures and times, AVFoundation's shown pictures and times, and FFmpeg's decoded sound equal the source's; stored samples identical; R3 passes. **Regression for #151:** A to MOV shows 218 pictures in AVFoundation, not 242.
3. Remux of A, B and C to MKV: refused with M1; nothing saved; no staging folder left.
4. Remux of B to MP4 with an AAC companion: refused with M2.
5. R3 fails on a hand-made output whose edit list was removed (monkeypatched `carry_edits` that does nothing).
6. Join: A, A', B and C each as clip 1 and as clip 2, whole and trimmed, into MP4, MOV and MKV: refused by the join check and by the job with M3 naming the clip; nothing saved. **Regression:** B as clip 2 of a whole MKV join (saved with 12 hidden pictures today) is refused.
7. Join of ordinary clips and lead-in joins themselves: unchanged (the existing suites pass).
8. A 3GP made by `ffmpeg -ss … -c copy` through the plain-copy path: MKV refused (M1); MP4 or MOV grafted, or refused with M2 if the path cannot graft.
9. Metadata and Properties writes on A keep its edit lists and 218 shown pictures (expected to pass already; guards D-042).
10. Guide test for the new paragraph (2.6).

### 2.6 Documents (part of the change)

- `docs/USER_GUIDE.md`: under Remuxing and Joining, "Files that hide pictures": what an edit list is in one sentence, what the app does (keeps them hidden in MP4 and MOV; refuses MKV and joins for now, and why), and that QuickTime Player's and Photos' trims make such files too.
- `docs/decisions/068-…md` and its README line (section 5). `docs/plans/exact-starts.md` section 6 (Limits): add the re-join and MKV limits. `docs/plans/run-plan.md`: P09b, P13a–P13c (section 3). `docs/PROJECT_PLAN.md`, `docs/HANDOFF.md`. Comment on #151 with the commit.

Risk: moderate (index writing, but a copy of tables the source already had). Build: Sonnet, medium. Review: Opus (R3b, with R3's fixes).

---

## 3. Later (after the release unless the owner asks otherwise), and the order with P10–P11c

| Package | Content | After | Why there |
|---|---|---|---|
| **P09b** | Section 2. | R3's fixes; **before P10** | Release blocker. Touches only `mp4_edits.py` (new functions), `remux`, `read_join_inputs`, `plain_copy.py`. Independent of P10–P11c. |
| P10, P11, P11b, P11c | As planned. **Add to P11b's acceptance:** an HEVC MP4 or MOV join with re-compressed starts has `hidden = 0`, can be joined again whole, and remuxes to MKV with every picture identical. Automatic then prefers re-compression for HEVC (D-050, 4.11), so after P11b only H.264 cuts (and HEVC beyond the limits) still make files that hide pictures. | — | P11b already reduces the problem; nothing in it changes. |
| **P13a** | **MKV from HEVC sources that hide pictures** (remux, and later joins): re-compress losslessly the shown pictures from the first shown picture of each stretch up to the next keyframe, and leave the hidden ones out, with P10's `stage_exact_section` and `verify_exact_section`. H.264 keeps M1. Also lifts M2: companions and conversions for grafted sources, by decoding sound with the edit list applied and placing new tracks by presentation time. | P11 | Needs P10's functions and P11's MKV assembly. |
| **P13b** | **Joins of single-edit files** (trimmed elsewhere). The clip's time origin becomes its first shown picture, in the worker (`frame_range_times`, `join_start_choices`, `trim_join_clip`) and the trim player (`ClipTimeline.origin`), so typed times (D-011) match what players show. A whole clip is planned as a section that starts on its first shown picture. Pictures the source hid are hidden again by the method chain of 4.11 (re-compression or lead-in in MP4 and MOV; re-compression in MKV for HEVC); where none can be used (H.264 into MKV, or B-frames under notice K), the join offers "Start at frame *K* instead" (the next keyframe after the first shown picture) rather than showing hidden pictures. New check: the pictures kept from a source that it hid are exactly those the plan hides again. | P11c | Uses the method chain and its settings. |
| **P13c** | **Joins of several-edit files**, including the app's own. Read packets with `-ignore_editlist 1` and apply the source's edits in the worker; a section becomes a list of shown stretches; `reordered_pictures` reads `ctts`; parts are made from the raw media; `plan_join_edits`, `section_starts` and `decode_delay_tables` take several stretches per section. MKV: re-compression at every inner stretch (HEVC) or M3. | P13b | Large and risky; Opus review. |

Then the M3 refusal shrinks to the cases P13a–P13c cannot cover, and D-068 is superseded by a new record.

---

## 4. The owner's question

**Background.** Since 1 December (D-065), when a joined section of an MP4 or MOV starts on a frame between keyframes, the app keeps the few pictures before it in the file and marks them "hidden", so that players start on exactly the frame chosen. Nothing is re-encoded. The joined file plays correctly in Apple's video engine and in FFmpeg, which IINA and mpv are built on (measured by decoding, not by watching); VLC may show one hidden picture at a join (already recorded). The review found that what happens to that file **afterwards** goes wrong: this app cannot use it in another join, and copying it into another container brings the hidden pictures back. Package P09b (section 2) stops the app itself ever doing that: it keeps the pictures hidden when remuxing to MP4 or MOV, and refuses, with a plain reason, to remux the file to MKV or to use it in a join. Proper support for joining such files again comes later (P13b, P13c). Other apps behave as they do with any file trimmed in QuickTime Player or Photos, which are files of the same kind: MKVToolNix, and FFmpeg copying into MKV, show the hidden pictures.

**The question.** Until the app can join its own exact-start files again (P13c, after the release), should a join into MP4 or MOV still hide lead-in pictures by default?

| Option | What it does for someone using the app |
|---|---|
| **A. Keep exact starts on (as now), with P09b** — recommended | Every section starts on the frame chosen. The joined file cannot be added to in a later join, or remuxed to MKV, until P13c; the app says so when it finishes the join, and refuses with a plain reason if tried. Joining again from the original clips works. |
| B. Turn exact starts off by default until P13c, with P09b | Sections between keyframes start at the keyframe before, a few frames early, as before 1 December; the app says how many frames early. Every file can be joined again and remuxed to any container. The exact start returns by default when P13c lands. (No setting before then: the "Exact starts in MP4 and MOV" setting is P11c.) |
| C. Like B, but bring the P11c setting forward so that a user can turn exact starts on, with the warning | As B by default; a person who wants exact starts can choose them and is told the limits of A. More work before the release (a Swift setting and the guide). |

**Recommendation: A.** It keeps the owner's requirement that a trim starts on the chosen frame; after P09b nothing wrong is ever shown or saved; the files are of a kind Apple's own Trim makes every day; and the limit is said plainly at the moment it matters. Choose B if being able to add to a joined file later matters more than frame-exact starts in this release.

This question is asked, not settled, because the principles pull both ways (exact starts that were required, against a file the app made no longer working in the app) and users would notice either way. D-065 was applied from principles, not answered by the owner, and the measured facts in 1.2 are new.

---

## 5. Decisions applied from the principles (listed, not asked), and issues to file

Applied (D-068, "Files that hide pictures: kept hidden in MP4 and MOV, refused for MKV and joins until supported"):

1. Never show pictures a source hid: MKV output and joins refuse (M1, M3) rather than show them ("never silently show wrong content").
2. MP4 and MOV remuxes carry the edit list through (measured exact), because that is a pure copy: no data lost, nothing re-encoded (D-044).
3. A refusal names the file, the reason and what to do instead; it never suggests a route that is wrong (today's notice I suggested MKV for B, which was the silently wrong route).
4. Every MP4 or MOV remux is checked for hidden pictures from the written index, independently of FFmpeg's reading (R3).
5. MKV for H.264 sources that hide pictures stays refused for good (E10: no lossless H.264 that common players decode).

Issues filed (#154 to #159, in this order: 1 is #154, 2 is #155, 3 is #156, 4 is #157, 5 is #158, 6 is #159):

1. Several-edit join sources (P13c).
2. Single-edit join sources and typed times counted from a hidden picture (P13b).
3. MKV and conversions for sources that hide pictures (P13a).
4. Slow-motion files (edits at another speed): what remux does with them today is not measured; FFmpeg is not known to honour edit speeds.
5. The trim player and `reordered_pictures` call several-edit files "B-frame" video (fixed by P13c; P09b's refusal stops it reaching a join).
6. VLC with the Matroska invisible flag: not measured (would need playing); only matters if FFmpeg ever honours the flag.

---

## 6. Not tested here

- QuickTime Player's own window, VLC, IINA and TVs (AVFoundation's reader and FFmpeg stood in; nothing was played).
- The graft with text subtitle tracks, chapter tracks, covers, Dolby Vision, HDR10+, rotated video, files over 4 GB (`co64`) and more than three edits; slow-motion files.
- Real phone recordings (the user's media was not touched; C is what AVFoundation's passthrough export writes, which is the same mechanism QuickTime Player and Photos use for a trim, but those apps were not run).
- The trim player's handling of single-edit files in the window (it was read, not run).

---

## As built (P09b)

Built 1 December 2026, not reviewed. Measured on generated 320x180 clips only; nothing was played. Where it differs from section 2:

1. **Record.** The rules are D-068; D-067 is the owner's answer to section 4.
2. **M2 is narrower.** A file that hides pictures but plays one stretch at normal speed (the usual trim) is converted, or given added tracks, by FFmpeg's ordinary copy, as before; refusing it would have stopped an export that gave a correct file (an AC-3 trim with an added AAC track showed the same 78 pictures as its source). Converting and adding are refused only for several stretches, another speed or a fragmented file. A file at another speed or in fragments is refused for any remux, which stops copies that worked before only if FFmpeg handled them; that was not measured.
3. **Stretches are counted per edit**, also where one edit carries straight on from the one before: FFmpeg's copy of such files showed 121, 151 and 181 pictures instead of 120.
4. **The last check (R3)** compares edit lists exactly only for copies whose edits were carried. FFmpeg's ordinary copy of a one-stretch file must show the same number of pictures in one stretch. Any other source (MKV included) must give an output that hides nothing. It also covers plain copies and the copy made by macOS, and runs last, before saving.
5. **Reading the index:** composition offsets are read as signed in either version of the table, as FFmpeg reads them; chapter picture tracks are not judged; a source whose index cannot be read is handled as before and logged. A single edit without a length plays to the end. A fragmented file counts as hiding pictures when its edit list has more than one stretch, starts after the first fragment's first picture or ends before the declared length.
6. **Writing:** the movie takes the source's movie clock, so every edit length is exact, and its headers take 64-bit times. Chapters are given to FFmpeg as the source reads them with its edits. FFmpeg adds an empty subtitle sample of no length at the end of a text track, which the matching allows. Should the edits of a one-stretch file not carry, FFmpeg's ordinary copy is made instead and checked.
7. **WebM** is refused like MKV. M1 and M3 have other wording where no picture is counted as hidden; M3 does not count places.
8. **Wording:** the completion message of 2.4 names Apple's video reader and FFmpeg as what was tested, instead of "Apple's players" (#152 point 3).
9. **Not covered:** only video tracks are judged. A file whose video plays once but whose sound has several edits (a join with notice J) is handled as before, and FFmpeg's copy of such a file was measured writing more sound than the source plays (#160).

## As built (after review)

Built 1 December 2026, not reviewed. Replaces point 9 above. Measured on generated 320x180 clips; nothing was played.

1. **Sound and other tracks (#160, D-070).** `mp4_edits.uneven_tracks` lists every track other than video and chapter tracks whose edit list has more than one non-empty edit or another speed. Remux and plain copy carry the source's edit lists for such a file (speed included) and check them; MKV, WebM, joins, and added or converted sound or subtitles are refused. A data track counts only where it is written to MP4 or MOV, and never in a join. The macOS copy must give such tracks the same edits. A join that lines a sound track up with edit lists (notice J) now says that the file cannot be joined again or remuxed to MKV.
2. **Pictures nothing can decode (#162).** Not counted as hidden: pictures stored after the first stored picture, a keyframe, but shown before it, where they need earlier pictures. HEVC: only the types that say so (RASL; the decodable kind, RADL, still counts). H.264: all of them unless the first picture is a restart picture (IDR). MPEG-2 and MPEG-4 Part 2: all of them unless the group header says the group stands alone. Other formats: counted as before, so a cut that hides such pictures is still refused for MKV and joins. Other hidden pictures, a lead-in on the same video included, count as before.
3. **PCM (#163 point 1).** A PCM track is compared by one hash of all its bytes, since FFmpeg groups its samples into packets differently in the two files.
4. **Damaged indexes (#163 points 2 and 3).** A zero clock is an unreadable index (handled as before). Sample counts of the timing tables must match the sample-size table, and a video track may not list more samples than the file has bytes, before any table is expanded.
5. **Message (#163 point 5).** Where adding or converting a track would change which pictures play (measured: QuickTime-style trims of H.264 and some HEVC B-frame video), the refusal now says to remux the file without adding or converting any track.
6. **Measured.** The app's own AAC beside AC-3 join (AAC longer), remuxed to MOV and MP4 and replaced in place: both sound tracks decode to the same samples as the source in FFmpeg and AVFoundation, with the same edits. Before the change FFmpeg's decode differed (and AVFoundation's for the AAC track). Cuts of open-GOP H.264 and HEVC (FFmpeg MKV and TS, mkvmerge split) copy to MP4 and MOV; MP4 cuts on a keyframe copy to MKV with the same pictures.


## As built (#166, 1 December 2026; not reviewed)

The open-group exemption in `mp4_edits.hidden_pictures` stays, because it is right at the start of a file: remux, copy and a first clip. It was wrong for a join, where a later clip's leading pictures are decoded against the clip before. The join now looks at what each part really starts with (`leading_pictures` in `src/remux_helper.py`: the packets after the first keyframe that are shown before it, and a decode of the first pictures to see which a decoder cannot show). A part after the first that begins with undecodable pictures is refused with a plain reason, whatever its container (MP4, MOV and MKV from mkvmerge or FFmpeg), checked in the join check for a clip used from its start and in the join for the part as cut or staged, so a start at a later keyframe, which drops them, still joins. A part whose such pictures have no time (FFmpeg's MKV cut) is refused in any place, and so is a first clip whose join fails while it begins with such pictures, with the reason instead of FFmpeg's "status 234" (#167 point 2). Remux is untouched. Measured: a section that starts at an open-group keyframe in the middle of a clip is exact for H.264 in MKV and MP4; for HEVC its first pictures come out in another order in FFmpeg (the known #72), with no picture missing or mixed.

**Terminal line (2 December 2026):** built in `451a8f1`, `e4d4c9f`, `e23837e` (package P09b, D-067, D-068, D-070; not yet independently reviewed). Section 3 (P13a to P13c, joining and converting files that hide pictures) is not built and is tracked in issues #154, #155, #156 and #158; this document is history and is no longer kept up to date.
