# What the other MeedyaSuite products can reuse from MeedyaMuxer

Updated 30 December 2026, from `wip`. First written 26 December 2026. What is new since then is in section F. **The library file names changed on 30 December (D-616): the plain names passed on earlier are withdrawn.**

MeedyaMuxer is the proof of concept for the suite, so what it learns is passed on (D-306). Work that reads, writes or converts sound, picture and subtitles is built once in MeedyaSuite-core where possible (D-307). "D-" numbers are MeedyaMuxer decisions, listed in `docs/decisions/README.md`. Code paths are in this repository; "engine" means `src/engine/` (the Python program that does the media work) and "app" means `src/apple/` (the Mac app).

## Before you rely on anything here

| Mark | Meaning |
|---|---|
| **Published** | In build 88 or an earlier pre-release. Its automated tests pass |
| **Test builds** | Only in internal builds after 88. Automated tests passed on the build 108 code, mostly with made-up files; the result for build 115 is in the handoff (`docs/HANDOFF.md`) |

Neither mark means that a person has tried it. Across the suite, take these as **not verified**:

- **New screens** have not been clicked through by anybody.
- **HDR10+ and Dolby Vision** have not been tried on real films.
- **Plex, Jellyfin and Synology** have not been tried with the files MeedyaMuxer makes.
- **Real discs** have not been saved from end to end.
- **No other company's AI tool has reviewed** the work done since build 88. Opus, from the same family as the builder, reviewed most of it.

**Before copying any of this to another repository:**

- MeedyaConverter, MeedyaDL, MeedyaSuite-core, MeedyaSubtitler and MeedyaSuite-tools are **public**. MeedyaMuxer is public since late December 2026 (confirmed 30 December), so links open. It still has no licence file, so its code may not be copied without the owner's yes.
- Leave out the names of real films used in testing and anything about signing accounts.
- MeedyaSuite-core and MeedyaDL use the MIT licence (anyone may reuse the code). MeedyaMuxer has no licence file. Moving its code there makes that code public, so it needs a licence check and the owner's yes each time (D-307).

## A. Features worth copying

### Copying and checking files

| Feature | Decision | Code | State |
|---|---|---|---|
| Copy a film without re-encoding, then compare a fingerprint (SHA-256 checksum) of every packet, the small chunks sound and picture are stored in, with the original | D-044, D-093 | engine `remux_helper.py` (`packet_hashes`) | Published |
| List every detail the new file cannot hold, with its value and effect; the person agrees to exactly that list | D-102, D-113 | engine `loss_items.py`, `inventory.py` | Published |
| Write MP4 and MOV with the index first, so playback starts sooner from a server. Not enough on its own; see section F | D-116 | engine `mp4_edits.py` (`make_fast_start`) | Published |
| The same step made fast for large files: 44 to 923 MB/s on a made-up 2.97 GB file | #718 | `71fb21dd`, `tests/test_b102_webopt.py` | Test builds |
| Show the step, a percentage and a measured time left; never a made-up one | D-146 | engine `job_progress.py`, `check_steps.py` | Published |
| Find working folders left by a crash and clear only those holding copies | D-147 | engine `leftovers.py`, `job_control.py` | Published |
| Keep the waiting queue through a quit or crash, and re-check each job on return | D-390, D-400 | app `QueueStore.swift` | Published |

### Chapters and joining

| Feature | Decision | Code | State |
|---|---|---|---|
| Chapter editor for MKV, MP4, MOV and MP3, with pictures and several languages | D-119 to D-128 | engine `chapter_save.py`, `chapter_mp4.py`, `chapter_pictures.py` | Published |
| Suggest chapters from scene changes, black pictures and silence | D-264 to D-272 | engine `chapter_suggest.py`, `chapter_signals.py` | Published |
| **Late-chapter rule.** MP4 and MOV chapters must begin at 0. A late first chapter moves to 0. If it is the only one, it must also run to its own end | D-090, D-558 | engine `remux_helper.py`, `tests/test_b109_lone_chapter.py` | Test builds (D-558) |
| Join clips without re-encoding, starting on any picture | D-038, D-071 to D-074 | engine `exact_sections.py`, `lossless.py` | Published |
| Ask all of a join's questions in one window, and check again when an answer changes | D-522 | app `JoinReview.swift`, `JoinReviewWindow.swift` | Test builds |

### Discs and subtitles

| Feature | Decision | Code | State |
|---|---|---|---|
| Read unprotected DVD and Blu-ray folders and images: titles, angles, versions, scenes | D-469, D-478 to D-484 | engine `disc_dvd.py`, `disc_bluray.py`, `disc_save.py` | Test builds |
| Read picture subtitles (PGS from Blu-ray, VobSub from DVD) into text, with a small table of proven corrections | D-300, D-391, D-446 | app `pgs_ocr.swift`; engine `ocr_corrections.py` | Published; keeping colour is Test builds |
| Turn animated sing-along subtitles into timed text with their colours | D-445 to D-452, D-617 | engine `singalong.py`, `pgs_states.c` | Test builds |
| One subtitle writer for SRT, WebVTT, TTML, ASS and MP4 text, with no ties to the app | D-449 | engine `subtitle_writer/` | Test builds |
| DVD subtitles: MP4 keeps the pictures and adds text; MOV adds text and saves the pictures beside the film | D-547 | engine `remux_helper.py` (`run_disc_save_job`) | Test builds |
| **Original subtitle files beside the video:** `<video name>.<language>.<ending>`, such as `Film.en.sup`; the second of one language is `Film.en.2.sup` | D-554 to D-557 | engine `subtitle_files.py`, `library_metadata.py` | Test builds |

### Library files and lookup

| Feature | Decision | Code | State |
|---|---|---|---|
| **Library names with the video's name in front:** `<name>-poster`, `<name>-fanart`, `<name>-clearlogo`, `<name>-thumb` (episode), `<name>.nfo`, `<name>.manifest.json`; see section F, 21 to 23 | D-616 | engine `library_metadata.py`, `tests/test_library_names.py` | On `wip`, newer than build 115 |
| A library package: tagged film, pictures, `.nfo` details file, `<name>.manifest.json` (the list of files made) and seek-preview pictures ("trickplay") | D-259, D-375, D-376 | engine `library_metadata.py`, `trickplay.py` | Published |
| Look up films and TV in several catalogues; apply a match silently only when it is clearly right, otherwise ask | D-213 to D-217 | engine `catalog_lookup.py` | Published |
| The same by hand in one window | D-537 | app `LookUpWindow.swift`, `LookUpSession.swift` | Test builds |
| MusicBrainz lookups for music and concerts | D-242 to D-246 | engine `music_catalog.py` | Published |
| `.meedyameta`: one file beside the video holding a full copy of its details, read as untrusted | D-248 to D-263 | engine `meedyameta*.py`, `docs/specs/meedyameta.md` | Published |

### HDR and sound

| Feature | Decision | Code | State |
|---|---|---|---|
| Add Dolby Vision 8.1 from HDR10+ or HDR10 without touching the picture | D-361 to D-363 | engine `hdr_metadata.py` | Published |
| Add Dolby Vision 8.4 from HLG, and HDR10+ by measuring each scene | D-549, D-552 | engine `hdr_metadata.py`, `hdr_measure.py`, `hdr_measure.c` | Test builds |
| Show one switch named for what the file has, and hide what cannot apply | D-549 | app `HDROptions.swift`, `HDRToggles.swift` | Test builds |
| Know the limit: HLG to 8.1 and Dolby Vision profile 5 need a new picture, so they belong in MeedyaConverter | D-550, D-551 | None; a rule | Not built |
| Recognise Auro-3D (height sound hidden inside ordinary sound) and protect it | D-012, D-051, D-069 | engine `auro_detect.py` | Published |
| Make Eclipsa Audio (IAMF), an open surround format | D-309, D-392 to D-397 | engine `iamf_create.py` | Published |

### FFmpeg builds

- **Public apps** carry their own FFmpeg with a licence that allows sharing (D-403, D-432). Published.
- Parts that may not be shared are never published.

## B. Ways of working that paid off

1. **One file per decision, searched before asking.** `docs/decisions/` holds more than 600 (to D-615). A small check (`tools/audit-checks/check_decisions_recorded.py`) confirms each is well formed and listed. It cannot tell whether a decision still matches the code.
2. **Strong model plans and reviews; cheaper model builds.** For Claude, Opus plans and reviews and Sonnet builds.
3. **Internal builds first, checks after.** The full test run takes about 100 minutes, so the owner gets a test build at once, marked "not yet verified". Never do this for a published build.
4. **Compile with the real build options.** `tests/real_app_compile_check.zsh` runs the build's own command and throws the result away. A plain type check misses some errors.
5. **Publish a DMG only,** with both it and the app inside signed, notarised (checked by Apple) and stapled (carrying Apple's approval), plus a checksum file (D-135).
6. **Build numbers only go up,** never back to 1 for a new version (D-225). Update checkers depend on it.
7. **One order for every option (D-518):** the choice for this file, then Settings, then the built-in default. A privacy permission is the exception: Settings is then a limit that one file cannot override (D-548).
8. **Shared layout for option lists.** One set of measurements lines up every tick, label and note, and columns are added as the window widens (`OptionLayout` and `OptionGrid` in app `OptionColumns.swift`).
9. **Publish in one safe step (D-395, D-399).** Keep the old files aside until everything has worked, then move them to the Trash last. If publishing fails, keep the finished work in a folder named "(not published)".
10. **Replace a file only when it is provably ours (D-555, D-556, D-619).** Being listed in an earlier list of files made is not proof; keep a checksum of each file and check it still matches (section F, 24). An `.nfo` or a similar file name proves nothing. In doubt, keep both and say so.
11. **Refuse early.** Find name clashes and lack of space before the long copy starts (D-142, D-555).
12. **Send one grouped pull request for dependency updates** per target (D-406).
13. **Tag blocked work** `blocked: no decoder or encoder` or `blocked: licence or patent`, in every project (D-308).

## C. Mistakes to avoid

| What happened | What to do instead |
|---|---|
| Checking a large MP4 searched the whole index again for every chunk. An 11 GB film took over 90 minutes for this step (#718) | Walk the index once. Keep a speed test with a file that has very many chunks |
| The same large file was rewritten twice, by two steps that did not know of each other (#718) | Let one step own the final rewrite, and test that it happens once |
| Two decisions disagreed: "a new lookup replaces the picture" and "keep another title's files". Both were right until titles shared a folder (D-376, D-553, settled by D-555) | Test every file rule with one title in the folder and with several |
| A subtitle file was sent to the Trash because a later run did not make it. It was the only copy (D-556) | Trash a file only when its replacement has been published |
| Each re-run added another numbered copy of the same subtitle (D-557) | Compare contents before choosing a new number |
| The app counted its own hidden working folder as another film (D-557) | Skip hidden folders when judging what a folder holds |
| A new module was left out of the app's copy list, so build 105 could not start its worker | Test by loading the program from a folder made only from that list |
| Running Python inside a signed app left a `__pycache__` folder and broke the signature | Use `python3 -B` near a signed app, and check the signature last |
| A saved signing setting disappeared before a release build, more than once | Test it before a long build |
| FFmpeg kept a lone late chapter's own length, so "Credits" labelled the first 32 seconds (D-558) | Compare chapter starts and ends with the plan after writing |
| FFmpeg reported success for Eclipsa Audio with its sound in the wrong order | Never take "finished without error" as proof; read the file back |
| Helpers compiled when first used failed on a Mac without developer tools (#712) | Build and sign every helper into the app. Fixed; the helpers now ship ready-made |
| Remembering every option froze old Settings values into new batches | Remember only what the person changed |
| Test builds quietly took an old FFmpeg by default (#676) | Print which tool was used, and fail if it lacks a needed part |

The rule about quoting reserved words in database queries does not apply to MeedyaMuxer, which has no database. It does apply to NetPLAYERapp.

## D. What belongs where

**These are suggestions, not decisions.** MeedyaSuite-core is written in Rust and MeedyaMuxer's worker in Python, so moving a part means writing it again and testing it against the same examples. One route already works: a small helper program built from core and shipped inside the app (D-389).

| Part | Suggested home | Tracker in core |
|---|---|---|
| Subtitle and caption writer | Core. The easiest to move: it has no ties to the app | #152 |
| Picture-subtitle clean-up and correction table | Core. Reading the letters stays in each app, because it uses Apple Vision | #142 |
| Packet fingerprint comparison | Core, beside its existing file check (`docs/checking.md` there), which does not say it compares with an original | #142 |
| Safe publishing of new files | Core. It already has its own rules (its decisions 015 and 035 to 037). Compare the two sets; do not port ours over them | #125 |
| Library names, subtitle names and "is this file ours?" | Core, with the per-player names of section F, so that every app makes and recognises the same names | #117 |
| Match ranking for lookups | Core, `meedya-providers` | #142 |
| `.meedyameta` reader and writer | Core, using the shared examples in `tests/vectors/meedyameta/` | #140 |
| Immersive sound tags and Auro-3D detection | Core | #136 |
| Eclipsa Audio rules | Core | #143 |
| Picture-shape signals and black bars | Core | #137, #153 |
| HDR measuring and Dolby Vision rules | Core, once tried on real films | None found |
| MP4 index and chapter writing | Core, later. Large and delicate; move it with all its tests | None found |
| MP4 playing-order layout and repair (section F, 1 to 3) | Core, later, with all its tests | None found |
| Disc reading | Core, later, after a real-disc test. MeedyaConverter has its own readers | None found |
| Windows, wording and option layouts | Each app. Copy the pattern, not the code, outside Swift | None |
| Queue, notifications, Dock and Finder features | Each app | None |

## E. Notes for each product

### MeedyaSuite-core (shared Rust library)
- **Reuse:** the table above. Start with the subtitle writer, then the naming rules.
- **Watch:** it is public. Its own rules for saving safely are newer and stricter than ours in places, so treat them as the starting point.
- **New (section F):** MP4 playing-order layout (1, 3), AAC speaker loss (4, 5), large uncompressed sound (6, 7), checks that find nothing (10), public-repository settings (18).
- **New, file names and picture safety (section F):** 21 to 27.

### MeedyaConverter (Swift converter for video, sound and subtitles)
- **Reuse:** the loss list, fingerprint checks for copied tracks, the option order (D-518), the per-player library names (section F, 21 to 23), and the one-window join review.
- **Takes over from Muxer:** HLG to Dolby Vision 8.1 and Dolby Vision profile 5, which need re-encoding (D-550, D-551). Its engine already has HLG-to-Dolby-Vision code; compare the two before adding more. Profile 5 also needs libplacebo in FFmpeg (#711).
- **Watch:** MeedyaConverter has its own disc, HDR and lookup code. Choose one version of each, rather than keeping two. It has a preservation plan (its #551) that these lessons fit into.
- **New (section F):** layout and repair (1 to 3), AAC (4, 5), sound storage and choices (6 to 9), refusals, worker contract, logs and join levels (12 to 15), public repository and code scan (18, 20).
- **New, file names and picture safety (section F):** 21, 25, 27.

### MeedyaPlayer (Mac player; design documents only so far)
- **Reuse:** the subtitle file names, so it finds `Film.en.srt` and `Film.en.2.srt` beside a film; chapter pictures; and the ready-made seek previews from a library package.
- **Watch:** a joined MP4 may hide a few pictures at the start, and the player must respect that (D-042, its #40). MKV may need more than Apple's own playback software.
- **New (section F):** files laid out in playing order (1; cope with the old layout too), hidden sound (9), logs (14), code scan (20).
- **New, file names and picture safety (section F):** 21, 22 and 27: find the pictures and sing-along files under these names.

### MeedyaManager (renames and organises media libraries)
- **Reuse:** the per-player picture names (section F, 21 to 23), subtitle names, the "is this ours?" rule and the "(not published)" folder. Move every subtitle that belongs to a film with it, and keep `.idx` and `.sub` pairs together.
- **Watch:** when renaming a film or episode, rename the files that carry its name with it, including pictures such as `<name>-poster.jpg`. Leave fixed names (`folder.jpg`, `Season01.jpg`, `season01-poster.jpg`, `.plexmatch`) as they are. Treat `.meedyameta` as a companion file (its #277).
- **New (section F):** layout and repair (1, 2), hidden sound (9), empty checks (10), replacing on network drives (11), one list of refusals and logs (12, 14).
- **New, file names and picture safety (section F):** 21 to 26.

### NetPLAYERapp (streaming service: PHP server, web app first, device apps later)
- **Reuse:** MP4 files with the index first, which start sooner over a network; seek-preview pictures; one language tag standard; and the loss list idea for any converted copy.
- **Watch:** the desktop screens do not carry over. Its server runs on shared hosting, so do long media work elsewhere. Database quoting rules apply here.
- **New (section F):** layout (1; check files already uploaded), AAC (4, 5), empty checks (10), workflows that fail to start (19).

### MeedyaDL (downloader for music and video; Rust and web technology)
- **Reuse:** checking a finished download against what was expected, safe publishing, the option order, and for pictures beside music videos, the names each player documents (section F, 21).
- **Watch:** its audience differs. Album folders follow music players' rules, so do not apply the film names to them without a decision. Our never-reset build number came from MeedyaDL.
- **New (section F):** 1, 2, 4, 5, 9, 10, 11, 13, 14 and 18.
- **New, file names and picture safety (section F):** 21 to 26.

### MeedyaSubtitler (subtitle editor; planning stage)
- **Reuse:** the subtitle writer, the text-reading lessons already in its #26, the correction table and the sing-along work (its #19). The sing-along text files are saved beside the film again (section F, 27).
- **Watch:** MeedyaMuxer no longer saves its reading drafts or review files (D-554). MeedyaSubtitler must open the original `.sup` or `.idx` and `.sub` files and read them itself. "Forced" and "SDH" are not in the file names, so ask the person or read the video.
- **New (section F):** subtitles stored at the end of MP4 files (1), sing-along files lost with a working folder (16), guide sentences (17), public-repository settings (18).
- **New, file names and picture safety (section F):** 27.

### Supporting repositories
- **FFmpeg-complete and MeedyaSuite-tools:** list every part, its version and its licence with each release (D-507). Libplacebo is the next part wanted (#711).
- **MeedyaDB, MusoViz and the MeedyaDL Docker wrapper:** only the ways of working in part B apply today.

## F. New since 26 December 2026

Numbers 1 to 20 are **Test builds**. Numbers 21 to 27 are on `wip`, newer than internal build 115. None has been tried on real players unless it says so.

| # | Lesson | Where | For | Why |
|---|---|---|---|---|
| 1 | **Index first is not enough.** Subtitles, captions and chapters stored in one block at the end of an MP4 make a player jump there for nearly every line. Store every track in playing order. A 100-second clip over a simulated 100 Mbit/s link: 168 requests and 5.5 s before, 1 request and 1.7 s after | D-594, #747 | Core, Converter, DL, NetPLAYERapp, Player, Manager | They make or serve MP4 files |
| 2 | **Offer a repair for existing files.** Check many files, say which need it, rewrite only the layout, compare every packet, then swap | D-596, D-600, #749 | Manager, DL, Converter | Libraries already hold such files |
| 3 | **Re-ordering traps.** Take a sound sample's size from the sound description, not the raw table. Do not drop large blocks of data that nothing points to. Treat uncompressed sound in chunks (one hour: 22.6 s and 9.2 GB of memory, then 1.4 s and 61 MB). Leave trimmed uncompressed sound in its old order and say so | D-597, D-601, D-602, D-604, D-605, D-608 | Core, Converter | Whoever writes MP4 code will meet these |
| 4 | **Apple's AAC encoder can leave speakers silent and still report success**: quad, 4.0, 6.0, hexagonal, 6.1 and octagonal. Use FFmpeg's own encoder there, and choose after any mix-down, not from the source | D-593, D-595, D-599, #748 | Core, Converter, DL, NetPLAYERapp | They make AAC |
| 5 | **Test each speaker, not only the result code.** Encode a tone in each channel, decode it and measure it | `tests/test_aac_apple_lossy_layouts.py` | Core, Converter, DL, NetPLAYERapp | This is how number 4 was proved |
| 6 | **Large uncompressed sound can be stored as ALAC (MP4, MOV) or FLAC (MKV)** with the same samples at less size. Each format names only some speaker layouts. Keep it uncompressed when the label would be wrong, when an editor's trim is stored in the file, or when floating-point sound goes over full scale | D-603, D-611 to D-613 | Core, Converter | Every converter faces this choice |
| 7 | **MKV cannot say where the speakers of uncompressed sound are.** Carry the stated layout beside the file, put it back after every temporary copy, and refuse only what cannot be known | D-582 to D-589, D-591, D-592 | Core, Converter | Otherwise speakers swap or go silent |
| 8 | **Never offer a choice that always fails.** Test every offered choice against the real job | D-587, D-588 | Converter, all apps | Wasted waits lose trust |
| 9 | **Trimmed sound may still be in the file.** In MP4 and MOV an editor may only hide the cut part. Tell the person before they share it; it is a privacy matter | D-614, #756 | Converter, Player, Manager, DL | People share files they think are cut |
| 10 | **A check that finds nothing to check must fail.** Ours passed when the tool listed no tracks | D-610 | All | Silent false passes |
| 11 | **Replacing a file on a network drive:** set the original aside under a name that says what it is, put the new one in place, read it back, and only then remove the original. After any error look at the drive; do not assume. Skip files with two names (hard links) and cloud files that are not downloaded | D-606, D-609, #750, #754 | Manager, DL | Connections drop half-way |
| 12 | **Find every reason a job would be refused at the start, in one list,** using the same code the job uses | D-566 | Converter, Manager | No more one failure at a time |
| 13 | **A contract test between the app and its worker:** feed the worker's real lines to the app's reader | D-570, `tests/test_worker_app_contract.py` | Converter, DL, all with a helper program | A changed word broke the window silently |
| 14 | **A log people can use:** version and settings at the top, each line once, the result at the end, and the failure reason also in the status line | D-560, D-561, D-575 | All apps | Support without screenshots |
| 15 | **When clips are matched, carry the dialogue level of the longest one,** or the converted part plays louder or quieter | D-567 | Converter | Level jumps at the joins |
| 16 | **Working files and results are different things.** We stopped saving a working folder (right) and also lost the sing-along text files kept in it (not noticed; found later by reading the code, and fixed by D-617) | D-554, D-617 | All | List what each folder gives the person before removing it |
| 17 | **Do not write a guide sentence nobody measured.** Ours said hidden sound was always kept; it is not | D-613, D-614 | All | Guide text needs evidence too |
| 18 | **Going public changes the to-do list.** Private vulnerability reporting, secret scanning, push protection and branch rules may not switch themselves on. Check each one | GitHub repository settings | Core, Converter, DL, Subtitler, tools | A public repository needs them |
| 19 | **A workflow can fail before it starts,** and then no check turns red. Look at the run list after merging | #765 | Every repository using the same backport workflow | Updates silently stop arriving |
| 20 | **A local code scan can pass having read almost nothing.** Count the files it read. CodeQL's Swift reader is Intel-only on macOS 27, so rely on GitHub's run | `docs/security-automation.md` | Converter, Player, Manager where they use Swift | False comfort |
| 21 | **Name sidecar files the way each player documents.** Films: `<name>-poster.jpg`; episodes: `<name>-thumb.jpg` (Kodi, Jellyfin, Emby); the same picture again as `<name>.jpg` (Plex, Infuse), with a switch. `<name>-fanart`, `<name>-clearlogo`, `<name>.nfo`. Emby documents backgrounds only under plain names | D-616; documentation and source-code research, not tried in the players | Core, Manager, DL, Converter, Player | Plain `poster.jpg` in a shared folder belongs to no one title |
| 22 | **One poster name does not suit every player, above all for seasons:** `Season01.jpg` in the season folder (Plex), `season01-poster.jpg` in the show folder (Kodi, Jellyfin, Emby), `<season folder name>-poster.jpg` in the show folder (Infuse). Write into the show folder only when it is clearly the show's, and replace nothing there. `folder.jpg` only in a folder of one title or one season | D-616 | Core, Manager, DL, Player | A player must look for all of them; a writer must not guess |
| 23 | **`.plexmatch` has no prefix.** Plex does not read `<name>.plexmatch` | D-616 | Core, Manager, DL | We had written the unread name |
| 24 | **A list of files made is not proof you made them.** Ours had also listed pictures it only kept. Record a checksum for each, and count a file as yours only while it matches | D-619 | All that replace or remove files | Otherwise a person's own picture is binned |
| 25 | **Without a fresh lookup, never replace, rename or bin an existing picture; only add missing ones.** Three rounds of cleverer rules still found ways to bin a picture the person chose (owner's decision) | D-621 | Core, Manager, DL, Converter | Simple and safe beat clever |
| 26 | **Even after a lookup, never replace a picture with a smaller one** | D-620 | Core, Manager, DL | Quality only goes down otherwise |
| 27 | **Sing-along sidecar names:** `<name>.<language>[.N].singalong.` then `ass`, `vtt`, `ttml` or `json`; notes as `<name>.<language>[.N].singalong-notes.md`. A `.txt` with the video's name is read as a subtitle by Kodi and Infuse. Never replace a different subtitle file; a notes file never stops a job | D-617, D-619, #768 | Subtitler, Core, Converter, Player | Players list sidecars they recognise |

## Posted to sibling projects (26 December 2026)

Each repository got a note at `docs/notes/learnings-from-meedyamuxer.md` on branch `learnings-from-muxer` (no pull request), and one new issue.

| Repository | New issue | Comments added on existing issues |
|---|---|---|
| MWBMPartners/MeedyaSuite-core | #160 | #117, #125, #136, #137, #140, #142, #143, #152, #153 |
| MWBMPartners/MeedyaConverter | #578 | #551, #560 |
| MeedyaSuite/MeedyaPlayer | #48 | #40 |
| MWBMPartners/MeedyaManager | #309 | #277 |
| MWBMPartners/NetPLAYERapp | #243 | none planned |
| MWBMPartners/MeedyaDL | #1639 | none planned |
| MeedyaSuite/MeedyaSubtitler | #28 | #19, #26 |

Issue links are `https://github.com/<repository>/issues/<number>`. Public repositories (Core, Converter, DL, Subtitler) got a version written for public reading.

### Posted again on 30 December 2026

One comment with the new lessons (section F) on each issue above:

- https://github.com/MWBMPartners/MeedyaSuite-core/issues/160#issuecomment-8224572284
- https://github.com/MWBMPartners/MeedyaConverter/issues/578#issuecomment-8224572856
- https://github.com/MeedyaSuite/MeedyaPlayer/issues/48#issuecomment-8224573335
- https://github.com/MWBMPartners/MeedyaManager/issues/309#issuecomment-8224573924
- https://github.com/MWBMPartners/NetPLAYERapp/issues/243#issuecomment-8224574481
- https://github.com/MWBMPartners/MeedyaDL/issues/1639#issuecomment-8224575018
- https://github.com/MeedyaSuite/MeedyaSubtitler/issues/28#issuecomment-8224575531

The notes on branch `learnings-from-muxer` were updated too in MeedyaConverter, MeedyaDL, MeedyaManager, MeedyaPlayer and MeedyaSubtitler. Those in MeedyaSuite-core and NetPLAYERapp were not (no local working copy); their issue comments carry the new lessons.

A second round the same day (the new file names and picture safety rules, section F 21 to 27), with the notes on `learnings-from-muxer` updated in the same five repositories:

- https://github.com/MWBMPartners/MeedyaSuite-core/issues/160#issuecomment-8232164738
- https://github.com/MWBMPartners/MeedyaConverter/issues/578#issuecomment-8232165158
- https://github.com/MeedyaSuite/MeedyaPlayer/issues/48#issuecomment-8232165571
- https://github.com/MWBMPartners/MeedyaManager/issues/309#issuecomment-8232165967
- https://github.com/MWBMPartners/NetPLAYERapp/issues/243#issuecomment-8232166362
- https://github.com/MWBMPartners/MeedyaDL/issues/1639#issuecomment-8232166775
- https://github.com/MeedyaSuite/MeedyaSubtitler/issues/28#issuecomment-8232167135
