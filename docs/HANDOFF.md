# Handoff (current state only; overwritten, not appended)

Updated 30 December 2026. "Reported" means an earlier session said so and it was not checked again for this page.

## Now: build 115 (30 December 2026): made, notarised, NOT yet verified

- Branch `wip` holds all current work. Main LLM: Claude Code. Next build number: 116.
- Version 0.38.0, build 115, from the commit that set `app_build=115`. Normal app and private Plus app are in the main checkout's `build/test/` (114 moved to `build/test/build114/`). The DMG and `.sha256` are in `.claude/worktrees/b115-build-final/build/release/`.
- The build script's checks passed: Developer ID signed, notarised (Accepted), stapled, accepted by Gatekeeper. Nothing published, tagged or released.
- Same app code as builds 113 and 114.
- Full test suite on this code: running; result not yet recorded here.
- NOT RUN: real Plex/TV playback, QuickTime, a real NAS, the app's windows, the Codex cross-review.
- The build printed Swift concurrency warnings in `MacRemuxHelperApp.swift`; one says it becomes an error in Swift 6 language mode. Not filed.
- Open: #765 (backport workflow fails to start). Waiting on the owner: try build 115; confirm the repository is meant to be public.

Older sections below are history and may be out of date.

## After build 114 (29 December 2026)

- Merged: #573 and #759/#762 into `alpha`; #760/#763 into `beta`; #761/#764 into `release-candidate`; #746 into `main`. `wip` has the same CodeQL 4.39.7 update and false-alarm entries.
- Open: #765 (the backport workflow failed to start, so fixes merged into `main` are not copied to other branches).
- CodeQL's Swift analysis cannot fully run on this Mac (macOS 27): its extractor is Intel-only, so SwiftUI macros fail under it, and native compiling is not seen by it. Use GitHub's run for it. A run that "succeeds" locally may have analysed almost nothing: count the files.

## Build 114 (29 December 2026): made, notarised, NOT yet verified

Branch `b114-build-final` (from `34e07ef4` on `wip`, plus the `app_build=114` commit). Version 0.38.0, build 114. Normal app, private Plus app and DMG all Developer ID signed, notarised (Accepted) and stapled; Gatekeeper accepts them. Nothing published, tagged or released.

Same app code as build 113: only `.gitignore` and `.gitleaksignore` differ.

Not verified (same list as build 113): the full test suite (NOT re-run since the 4 stale tests were fixed), real Plex/TV playback, QuickTime, a real NAS, the app's windows, and the Codex cross-review.

## Build 113 (29 December 2026): made, notarised, NOT yet verified

Branch `b113-build-final` (from `f637c74e`, plus the `app_build=113` commit). Version 0.38.0, build 113. Normal app, private Plus app and DMG all Developer ID signed, notarised (Accepted) and stapled; Gatekeeper accepts them. Nothing published, tagged or released.

Changed since build 112:
- The guide's hidden-sound paragraph now states the measured facts (D-614); the bundled `USER_GUIDE.md` no longer contains "The app does not remove hidden sound".
- Four stale tests fixed, and the Fix Streaming Layout sheet can now be resized (D-615).

Not verified: the full test suite failed 4 stale tests on build 112; they are fixed but the suite was NOT re-run on 113. Real Plex/TV playback, QuickTime, a real NAS, the app's windows, and the Codex cross-review are all not verified.

## Branch b114-consolidated (28 December 2026, not yet reviewed)

- Heads merged: `origin/b113-fix-layout` (003c9266, repair action and network drives D-606), then `origin/b113-mp4-layout` (13ac9743, layout rewrite D-594/597/601/602/604/605), then `origin/b112-aac-fallback` (c9d07646, AAC last resort D-593/595/599). All conflicts were additive (decision index rows, this page).
- Added here (D-607, not reviewed): `layout_state` now says "left in its old order: <reason>" (state `not supported`) for an index-first file whose data cannot be re-ordered (trimmed PCM D-605, unit limit D-602/D-604); `layout_repair.repair` skips it with code `old order`; a trimmed file with the index at the end still gets the index move. Tests: `tests/test_layout_state_old_order.py`.
- NOT reviewed: the repair action after the fixes, the `layout_state` wiring. NOT RUN: full suite, a build, players/Plex, Codex review.
- **D-603 built (28 Dec 2026, not reviewed):** 24-bit, 32-bit and float PCM is stored as ALAC (MP4/M4V/MOV; FLAC where ALAC has no such layout) or FLAC (MKV); 16-bit unchanged. Setting `deepPCMStorage` (app-wide) and per-file "Large uncompressed sound", job keys `deep_pcm` / `deepPCM` (`compress` default, `keep`). Joins stay PCM and convert in a last step (`store_joined_deep_pcm`). Eclipsa/IAMF copy stays 24-bit PCM. Code: `plain_copy.deep_pcm_form`, `remux_helper.plan_deep_pcm`. Tests: `tests/test_deep_pcm_storage.py`. Guide wording is in the D-603 file (USER_GUIDE.md/README not edited here: another branch).
- **Step 6 NOT built (issue #753):** MP4/MOV with edit lists (hidden pictures, uneven sound edits) keep PCM with a Run Log reason. NOT RUN: build, players/Plex, Codex review, full suite.
- Heads merged on top (28 Dec 2026): `origin/b113-mp4-layout` c6a4c04d (D-608 sound-only PCM, trimmed mu-law/A-law/NONE) and `origin/b114-docs` b8380710 (guide and README text). Conflicts additive only (decision index, this page).
- Docs: User Guide and README now checked against the D-603 code (setting name and place, cases that stay PCM, FLAC-in-MP4 layouts, edit-list case); markers removed. NOT reviewed. Found: the plain-copy path (`_remux`) only plans deep PCM for .mkv/.mp4/.mov, while `plan_deep_pcm`, the join step and the app say M4V too; the guide says MP4 and MOV.
- **D-610 (28 Dec 2026, not reviewed):** `packet_digest` no longer passes by checking nothing when ffprobe fails or lists no streams (it runs FFmpeg, which then refuses honestly); new `tests/test_packet_digest_probe_failure.py` (MKV, MOV AAC, MOV PCM). NOT RUN: full suite, a build.
- **D-611 (28 Dec 2026, not reviewed):** review fixes for D-603: trimmed remux (cut step keeps sound, sound check accepts ALAC/FLAC), disc saves honour `deepPCM` (joined MKV keeps sound), failed last join step keeps the PCM join, no made-up track names, trimmed-sound edit lists stay PCM, exact 32-bit ALAC copy kept, smaller wording fixes; tests `tests/test_deep_pcm_review611.py`. NOT RUN: full suite, a build, players/Plex, Swift compile (one tooltip string).
- **D-612 (28 Dec 2026, not reviewed):** second review of D-603: PCM/LPCM in a track name saves to MKV again (expected and written names agree, also MKV capitals and the Matroska restore), stored PCM keeps its place in the track order, unreadable edit lists keep PCM with a reason, hidden sound dropped by a trim is said in the Run Log and the promise in D-611/guide corrected, plain failure words, peak exactly +1.0 stays PCM. Tests `tests/test_deep_pcm_review612.py`. NOT RUN: build, players, Codex review.
- **D-613 (28 Dec 2026, not reviewed):** owner removed the false hidden-sound Run Log line and the guide's promise about it (issue #756 tracks a correct notice); deep PCM counts as lossless stored or kept, so track order holds beside kept float PCM; any ordinary failure of the join's last step keeps the PCM join in plain words. Tests `tests/test_deep_pcm_review613.py`. NOT RUN: build, players, Codex review.
- **D-614 (28 Dec 2026, text only, not reviewed):** guide's "Sound an editor trimmed" paragraph corrected to the measured facts (both trimmed: MP4/MOV keep it hidden, MKV refused; sound only: hidden part mostly gone; Trash copy only). Small points in #757.
- **D-615 (29 Dec 2026, not reviewed):** the 4 build-112 suite failures fixed (3 stale tests, plus Fix Streaming Layout sheet now resizable; guide nested bullets flattened). Swift compile check passed; full suite NOT RUN.
- Build 112's bundled guide contains the false paragraph; a text-only build 113 should follow.
- Next: Opus reviews (code and docs), then build 112 with `app_build=112`.
- No CHANGELOG file exists, so the user-visible changes are in the guide's "New since build 111" line.

## Branch b113-mp4-layout (28 December 2026, not yet reviewed)

- Web-optimised step now stores all tracks' samples in playing-time order (D-594, issue #747); `already_web_optimised` also checks it. Tests: `tests/test_mp4_layout_interleave.py`. NOT RUN: players/Plex, Codex review, the full suite.
- Review round 1 fixes (D-597, issue #747): old QuickTime sound with a wrong sample size is no longer cut (size comes from the sound description; media bytes must be kept); sparse-picture files are judged against the writer's own order and fall back to the box move instead of giving up. Tests: `tests/test_mp4_layout_sparse_and_pcm.py`. NOT RUN: round 2 review, players/Plex, the full suite.

- Review round 2 fixes (D-601, issue #747): chapter saves of MOV files with PCM sound are no longer refused (PCM compared as one hash of its bytes after the re-order); µ-law/A-law format sets no longer clash; 24-bit `ipcm`/`fpcm` take their size from `pcmC`. Tests: `tests/test_mp4_layout_pcm_compare.py`. NOT RUN: round 3 review, players/Plex, the full suite.
- Round 3 (D-602, issue #747): after a re-order the description number of every sample is compared (not the raw `stsc`), and an already web-optimised file over the sample limit now says in the Run Log that its tracks stay in old order. Tests: `tests/test_mp4_layout_description_and_limit.py`. NOT RUN: review, players/Plex, the full suite. Not found in src: `layout_state`.
- Round 4 (D-604, issue #747): long uncompressed PCM is re-ordered chunk by chunk, so the 12 million sample limit no longer stops it (1 h 48 kHz PCM MOV: 22.6 s and 9.2 GB before, 1.4 s and 61 MB after, now re-ordered). Tests: `tests/test_mp4_layout_pcm_units.py`. NOT RUN: review, players/Plex, the full suite.
- Round 5 (D-605, issue #747, owner: old order for trimmed PCM): a MOV/MP4 whose PCM sound is trimmed by an edit list is no longer re-ordered (index moved only, as build 111) so chapter, title and metadata saves are not refused; the Run Log says so (`mp4_edits.TRIMMED_PCM_REASON`, stable for the repair scan `layout_state`). Tests: `tests/test_mp4_layout_trimmed_pcm.py`.
- Round 6 (D-608, issue #747): a sound-only PCM MOV/MP4 now saves (packet check skips the listing when only PCM remains); trimmed mu-law, A-law and NONE-tagged PCM keep the old order like other PCM; a speed-changed sound edit counts as trimmed. Tests: `tests/test_mp4_layout_sound_only_and_law.py`.
- Found, not fixed: metadata save of a file with no picture is refused for every codec ("No playable video dimensions available"), older and unrelated to PCM.
- NOT RUN for round 5: review, players/Plex, the full suite.

## Branch b113-fix-layout (30 December 2026, engine and app halves built, not yet reviewed)

- Merged `origin/b113-mp4-layout` (c8a29ca2: D-594, D-597, D-601) into this branch; conflicts only additive (`layout_state` beside `layout_refusal` in `mp4_edits.py`, decision index rows). Not yet reviewed.
- Merge checks: see commit message; NOT RUN: full suite, a build, players/Plex.
- **Fix streaming layout** (D-596, issues #749 and #750; cause #747), engine side from `b113-mp4-layout` `67232d07`: `layout_state` in `src/engine/mp4_edits.py`; `src/engine/layout_repair.py` (`refusal`, `repair`); worker commands `--layout-scan` and `--fix-layout` in `src/engine/remux_helper.py` (files come as `{"files": [...]}` in the settings' `metadataEdits`; lines `MEEDYA_LAYOUT_SCAN=<token>:<json>` and `MEEDYA_LAYOUT_RESULT=<token>:<json>`); `.meedya-layout-` working folder kind; `layout_repair.py` added to `BuildApp.command`. Tests: `tests/test_layout_repair.py`, `tests/test_layout_worker.py`, `LayoutLinesFormat` in `tests/test_worker_app_contract.py`.
- Two-name files and all cloud files (placeholders, synced folders) are skipped and listed; cloud support is #750.
- **App half built (Steps 5 to 7):** `src/apple/LayoutFix.swift` (decodes `MEEDYA_LAYOUT_SCAN` / `MEEDYA_LAYOUT_RESULT` with the run token; the sheet, result and stop sentences), `src/apple/LayoutFixSheet.swift` (the sheet), the `.layoutFix` queue kind (`QueueJobs.swift`, `QueueStore.swift` version 2, `QueuePane.swift`, `MacRemuxHelperApp.swift`: `addLayoutJob`, `fixLayout(of:)`, `chooseLayoutFix`), `DroppedFiles.scan(..., layout:)` (keeps cloud stubs, stays on one disk), `EngineCall.run(payload:)`. Jobs menu and row menu item "Fix Streaming Layout…". The check runs 25 files per worker call so "Checking 30 of 52…" moves and Cancel is quick. A cloud stub found in a folder is passed on under its own name (the worker names a stub "only in the cloud"); it is not mapped to the real name, which would not exist on disk. Also: `source_problem` in `remux_helper.py` names the real reason when a source cannot be used (replaces the one "Choose an MKV, MP4, M4V or MOV source file." sentence). Tests: `tests/test_layout_fix_app.py`, `tests/layout_fix_check.swift`, `LayoutLinesFormat` in `tests/test_worker_app_contract.py` (real worker lines through the Swift decoders), `tests/test_source_problem.py`, queue checks in `tests/queue_jobs_check.swift` and `tests/queue_store_check.swift`. User guide: "Fix Streaming Layout".
- **NOT RUN:** the full test suite; Codex review (rule A6); the app windows on screen (the sheet, the menus and the queue row were only type-checked and source-checked); restoring a saved layout job through the app's own `QueuedRemux(restoring:)` (the saved-file side is tested); a very large folder; hard-linked files in the app; a real Plex or player check of a repaired file; any real cloud folder (no cloud support in this release, #750).

- **29 Dec 2026, branch `b112-aac-fallback` (not yet reviewed, not built):** D-593 FFmpeg's built-in AAC encoder is the last resort after FDK and Apple's (fallback when `aac_at` is missing, and a one-time retry with a Run Log line when it fails); tests in `tests/test_aac_last_resort.py`. **D-595 (same branch, not yet reviewed):** AAC copies of quad, 4.0, 6.0 and 6.1 use the built-in encoder because Apple's (`aac_at`) empties speakers there (#748); tests in `tests/test_aac_apple_lossy_layouts.py`.
- **28 Dec 2026, `b112-aac-fallback` (not yet reviewed):** D-599 round-3 fixes: the Apple-AAC layout list is re-checked after any mix-down (4.1 to 4.0) and octagonal is added; Run Log names the encoder(s) really used; dates of D-593/D-595 corrected to 28 Dec.

## Build 111 (28 December 2026) - read this first; older sections below are the b110 state

- **Made, notarised and stapled, NOT YET VERIFIED:** version 0.38.0 build 111, from branch `b111-build-final` (`b111-fixes` `1317373c` plus the one-line `app_build=111`). Normal app `build/test/MeedyaMuxer.app` and private Plus `build/test/MeedyaMuxerPlus.app` in the main checkout (build 110 is in `build/test/build110/`). The Plus copy is never published (D-333).
- **Checked on the finished apps:** `codesign --verify --deep --strict`, `spctl` ("Notarized Developer ID") and `stapler validate` pass on both; `CFBundleVersion` 111; no `__pycache__` (also after a `python3 -B` import of `remux_helper`); all listed helpers present, Plus also has `ffmpeg-fdk` and `ffprobe-fdk`.
- **DMG:** `build/release/MeedyaMuxer-0.38.0-build111-macOS-arm64.dmg` (54 MB) inside the build worktree `.claude/worktrees/b111-build-final`, not in `build/test/`. Signed, notarised, stapled; holds the normal app only (no FDK content). Not published.
- **Fixes in this build (Opus review, clean after fixes):** S1 to S4; the smaller findings are in issue #745.
- **NOT RUN:** playing on players, TVs or Plex; Codex cross-review (rule A6); real-window checks of the app; the full test suite on the final code (it last ran before these fixes).
- **Next:** the owner tries build 111; then Codex review; then the questions below. Publish only when asked.

## Summary

- **Build 110 WAS MADE on 28 December 2026** (not yet verified; no Codex review) from branch `b110-build-final` (`consolidate-b110` `373dfd12` plus the one-line `app_build=110`). Normal and private Plus apps are in the main checkout's `build/test/` (build 109 moved to `build/test/build109/`); both notarised and stapled; codesign, spctl, stapler, `CFBundleVersion` 110 (0.38.0), no `__pycache__` and a 90-module worker import all checked. NOT RUN: players/TVs/Plex, the Codex review, real-window checks of the app. The older text below on this page about build 110 not yet made is superseded.
- **Code for build 110:** branch `b110-int` at `cddbbee8` or later (this page was added on top of it). It holds the worker work W1-W5, the join fixes J1 to J6, the app work A1 to A6 and three rounds of review fixes (D-560 to D-582).
- **Build branch:** `b110-test-build` at `45cdecf4` has `app_build=110` and an older recipe, but is based on the OLDER `053cce66`. It must be rebuilt on the current `b110-int` head before the build.
- **Newest published build: 88** (0.36.1), an alpha pre-release. Nothing later has been published, tagged or merged into a protected branch.
- **Test suite on the final code (`cddbbee8`):** was still running at the time of writing (log `/private/tmp/claude-501/s/905453578315/scratchpad/fix-tests/full18.log`, may be cleared). Result UNKNOWN until read.
- **Branch `b110-fix4app` (app fixes, not yet reviewed):** #733 Copy for Support finds the newest job when times are shown and always keeps the header (built once per log); #729(4) Remove Clip with one clip left starts no join; #729(6) a waiting Queue row says "will not be kept". Not yet merged into `b110-int`.
- **Waiting on the owner:** the notary profile, the questions below, and any publishing.
- **Main AI tool:** Claude Code. **WIP branch:** `wip`.

## Resume here

1. **Read the suite result** in `full18.log` (look for `Ran N tests` and `OK` or `FAILED`). If the log is gone, run `tools/run-all-tests.zsh` from a worktree on the `b110-int` head. Fix nothing until it is read.
2. **Owner re-creates the notary profile** (never read, ask for or type the password): `xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <their Apple ID> --team-id Y5XK559SV9`. The only allowed test is `xcrun notarytool history --keychain-profile MWBMPartners-Notary`.
3. **Re-base the build branch:** make a new branch from the `b110-int` head and re-apply the one-line `app_build=110` change in `BuildApp.command` (from `45cdecf4`), or merge `b110-test-build`. The tool-input recipe (see "Building: traps") is on this page.
4. **Make build 110** with `tools/make_test_build.zsh` (normal app and private Plus copy, notarised). The scripts `run110.zsh` and `realtypecheck110.zsh` in the session scratch folder may be gone; the recipe in "Building: traps" replaces them. Check `spctl`, `stapler` and `CFBundleVersion` yourself.
5. **Then:** an Opus review is already done three times (below); the Codex cross-review (rule A6) has still never been done.

## Owner's decisions of 27 December (recorded in `docs/decisions/`)

- **Run Log** sits at the bottom of each tab, can be folded, and has "Open in Window" (D-560).
- **The review window** folds the group "Looks right (N)" (D-563).
- **Converted clip's dialogue level:** a converted clip carries the dialogue-level number of the LONGEST input file (the film). If that file has none, the clip is marked "play as it is" (D-567).
- **Review round 3:** the owner chose a one-condition fix for the PCM speaker layout, then build (D-582).
- **PCM speaker layouts, step 1 (D-583):** PCM is allowed for every named layout (3.0, 3.0(back), quad(side), 3.1, 7.1(wide) and so on) in MP4 and MOV, which state the layout. Built on branch `b110-pcm` (cut from `b110-int` at `b03bd894`, not yet merged, not yet reviewed). MKV is unchanged; the MKV setting (Microsoft form) is decided and is the follow-up step 2. Review round on `aae638f5` found two serious faults, fixed on this branch (not yet re-reviewed): an untouched PCM track lost its stated label (S1), and an unstated 3 or 4 channel MKV PCM track was joined under FFmpeg's guess (S2, now refused early and by the job). Known gap: an MKV source whose PCM states no layout, joined with a Dolby clip, is still refused as a layout mismatch. A second re-check (R1) found the S1 fix refused plain stated 5.1/7.1 PCM from MOV against unstated PCM or made silence; fixed (stated 5.1 or 7.1 agrees with unstated PCM of 6 or 8 channels, silence is labelled), not yet re-reviewed.

## Branch `b110-fix4` (cut from `b110-int` at `2a58b47b`; not merged, not reviewed)

- Step 1 (D-584, #741): a join into MKV refuses PCM whose speaker layout MKV cannot state, early and in the job. Done on the branch.
- Step 2 (D-585, #740a): the stated PCM layout is put back after temporary copies, for every output, in `stage_for_append` and `trim_join_clip`.
- Step 3 (D-586, #736): PCM tracks naming the same speakers differently agree in a join (unstated or stated 5.0/5.1/7.1; 5.1 with 5.1(side); 5.0 with 5.0(side)); an exact match is taken first.
- Step 4 (D-587, #740 b/c, #737): choices that always failed are no longer offered (same-size different speakers for PCM/FLAC/ALAC; a matched PCM clip MKV cannot label or with unstated 3/4 channels); PCM refusal names FLAC only where FLAC works. Left: unstated 5.1 PCM matched to a stated 5.1(side) clip is still offered then refused.
- Step 5 (D-588, #740d): Mix between speakers FFmpeg's surround filter cannot upmix (53 pairs, measured on both FFmpeg builds) gives a plain sentence and is not offered.
- Review fix S1 (D-589, #740): a converted PCM track whose layout was only restored in the plan (trimmed or paired MOV clips) is decoded with its real speakers (`channelmap` first), so the 3.0 centre and quad(side) surrounds no longer go silent. Not yet reviewed.
- Review fix S2 (D-591, #736): tracks the person paired are matched by their slot; only an unpaired clip takes the exact match first (paired rows were crossed in MKV). Not yet reviewed.
- Review fix S3 (D-592, #736/#737): PCM 5.1(side) and 5.0(side) agree with unstated PCM of the same size (an MKV states neither name), so the 14 joins that worked before are made again; 7.1(wide) still does not agree. Not yet reviewed.

## What each review round found and fixed (Opus, same company's AI)

- **Round 1:** three serious problems (S1 to S3), fixed.
- **Round 2:** gaps and lengths in joins, holes in MP4 sound, PCM 5.1; fixed.
- **Round 3 and the final check (`cddbbee8`):** PCM speaker layout. An unstated layout is allowed only for 5.0, 5.1 and 7.1; the early check steers to FLAC (D-582).
- **Left as smaller issues** (not fixed, each ends in a refusal with nothing saved): #728 to #733, and the new #734 (MOV/MP4 unusual layouts still offered PCM), #735 (5.0 PCM in MOV), #736 (PCM 5.1 film plus Dolby Digital 5.1 clip: the likeliest one a real user meets), #737 (PCM film in MKV with no stated layout), #738 (decision records still say "Not yet implemented"; owner to decide).

## Not verified for build 110

- No real window has been opened; nobody has clicked through the Run Log or the review window.
- No real Lion King join has been run through the app.
- No listening test of converted loudness or of PCM.
- No Codex (different AI tool) cross-review of any of this.
- The final suite result (above).

## What the owner should try after build 110

1. **Lion King join as MOV:** it must refuse at Check Clips, with a "Use MKV" button. Then the same join as MKV.
2. The Run Log on each tab (fold, Open in Window), and the new review window with "Looks right (N)".
3. Earlier build-109 items, still untried: a single chapter that starts late (D-558), and plain `folder.jpg` only (D-559).

## Owner's new requests, 26-27 December 2026 (not yet built; planning in progress)

Plan being written by an Opus agent: `docs/plans/b110-runlog-and-join-review.md` on branch `b110-plan` (read it first; owner questions come from it).

1. **Run Log placement.** The owner says the Run Log is only on the Remux tab (the Joining tab's own screenshot shows one too; the plan checks every tab). Asked: put the log at the bottom of every activity tab, or make a tab that holds only the Run Log? Needs a recommendation, then the owner's choice.
2. **Run Log content review.** Review everything the log says for remux, join, queue, Properties, Metadata and Look Up & Tag; add what would help (the join log has no version line, no track lists and no result path; the same lines repeat three or four times; a failure shows a Python traceback line).
3. **Join review window ("Review before joining").** The owner finds it less friendly than the old one-line-per-track form. Labels are not aligned, headings blur into rows, two output tracks can have the same heading ("Subtitles: eng · dvd_subtitle" twice: from the log this is two different English subtitle tracks of clip 3, tracks 6 and 7, not two tracks from each file, so a labelling weakness; the plan checks the code), the agreement box scrolls out of view. Wants a clearer layout.
4. **Join failure seen on 27 Dec** (Lion King clips TB1_t02, UB2_t04, UB2_t103): the output was MOV, not the MKV the owner meant, and the join stopped after 6 seconds: clip 3's DTS sound has a 0.038 s hole at 668.240 s, which MP4/MOV cannot hold ("Choose MKV output"). The plan looks at why MOV was selected, running this check earlier (Check Clips or on choosing the format) with a one-click switch to MKV, and showing the reason in the status line instead of only the log.
5. **Dolby Vision profile 5 question.** Answer: D-551 (issue #711): MeedyaMuxer leaves profile 5 unchanged with a one-line reason; converting it needs a re-encode with colour conversion (libplacebo), left to MeedyaConverter; libplacebo is to be bundled in the Plus FFmpeg and FFmpeg-complete. The plan adds what HandBrake does and whether that changes anything (it only reopens D-551 if a measured fact makes it unworkable).

## Where the work is

| What | Where |
|---|---|
| WIP branch | `wip`, checked out in the main checkout, at `583af1ce`. It is far behind `b110-int` |
| Integration branch (all current work) | `b110-int` (head `cddbbee8`, plus this page), pushed |
| Build branch | `b110-test-build` at `45cdecf4`, based on the older `053cce66`: re-base before use |
| This page | `b110-handoff`, fast-forwarded into `b110-int` |
| Older test builds | `build/test/build97` to `build100`, `build102` to `build105`, `build107` to `build109` |

- `wip` has two commits that `b110-int` lacks: `7adea2b1` (an old handoff) and `583af1ce`, which added a 235 KB sound file, `o.m4a`, at the top of the repository (looks like a stray).
- Build 105 is broken (a Python file was not copied into the app). Do not test with it.

## Done since the earlier handoff

Decisions are in `docs/decisions/README.md`; only the numbers are given here. Every commit says "not yet reviewed"; see "Verified and not verified" for the reviews that did happen.

| Area | Decisions, issues, commits |
|---|---|
| Options: which setting wins, remembered Batch Defaults, groups, plain names, `i` notes | D-518, D-519, D-524, D-525, D-530, D-532; `0d7e0f69`, `0ab96803` |
| Input list and Queue: badges, Stop Reading, folders, row menus, Undo, drag to reorder | D-520, D-526 to D-529, D-531, D-533, D-534, D-546 |
| Joining: one review window, Check Clips, refusal box, clip lengths, Play the Join, alerts | D-522, D-523, D-535, D-536, D-538 to D-542, D-545; #685 |
| Look Up & Tag in one window; cover picture row | D-537, D-544, D-548; #493, #705 |
| DVD picture subtitles in MP4 and MOV | D-543, D-547; #704 |
| HDR10+ and Dolby Vision by adding data, without re-encoding the picture | D-549 to D-552; #710; helpers now shipped in the app, #712, `ed0b7d2e` |
| Large MP4 files: the "index first" rewrite is fast and done once | #718, `71fb21dd` |
| Batch Defaults layout: rows line up, more columns in a wide window | `a2c8e666` |
| Plain library file names, including `folder.jpg` | D-553, D-559; #568, `7fc0860b` |
| Original subtitle files beside the video, `<video name>.<language>.<ending>` | D-554; `7f30e29a`, `80aefd2b` |
| Never replace or trash a file that may be someone else's | D-555 to D-557; #720, `637cdef9` |
| A single chapter that starts late | D-558; #721, `98ecb690` |

## Verified and not verified

**Verified**
- Full suite on the build 108 code (`637cdef9`): 5453 tests OK, 5 skipped.
- Build 109: signature, notarisation and build number, checked directly on both apps.
- #718 on a made-up 2.97 GB file: 44 MB/s before, 923 MB/s after, with the file already in memory.
- Opus reviews (same company's AI, not the independent one the rules ask for) of builds 102 and 105 to 107. Serious findings were fixed; the rest are in #717, #719 and #720.

**NOT verified**
- **The build 109 suite result**, and any use of build 109.
- **Any real window.** Nobody has clicked through the new screens. They were checked by rules, source checks and type checks only. VoiceOver was not tried.
- **Real HDR10+ or Dolby Vision films.** Only made-up clips were used.
- **Plex, Jellyfin and Synology**: how they read the new file names is not known. No real network drive was tried.
- **A real disc:** no real DVD or Blu-ray save, and no check of which players show DVD picture subtitles in MP4.
- **#718 on a real 11 GB file** from a slow or cold disk.
- **Independent review by a different AI tool (rule A6, Codex): not done for any of this work.**
- D-557 has had no independent review, by the owner's choice (two small fixes, no more rounds). D-558 and D-559 have had none either.
- A Mac without Homebrew or Apple's developer tools.

## Questions for the owner

1. **Edit Options for one file:** should it use the same self-adjusting columns as Batch Defaults? It still has two fixed columns.
2. **Joining, "Cancel and Change Format" (D-523):** issue #686 lists this old button as still to be changed. It is no longer in the app; the one review window replaced it (`e3db93ee`). Can that point be closed? A pop-up with "Choose MKV" remains for a queued join held because its sound would drift.
3. **Joining, old buttons:** the bottom "Preview and Trim…", "Use Again" and the "Remove" button do the same as the new buttons on each row. Keep or remove?
4. **Remuxing, Time/Frame switch:** it still clears typed sections after asking. Joining now converts them (D-540, #452). Do the same here?
5. **Decision records:** the "Where" line of 35 records (D-518 to D-552, D-522 among them) says "Not yet implemented", though most are built. Records are never edited; may that one line be brought up to date?
6. **Look Up & Tag:** the old button is still beside "Look Up & Tag in a Window…", and the old Resolve questions were not moved into the window. The window has no MusicBrainz row, and downloading pictures is off until ticked. Is each of these right?
7. **A folder shared by several titles:** only the first title's `manifest.json` (the list of files a package made) is saved, because D-553 allows no other name. The Run Log says so. Is that enough (D-555, #568)?
8. **Subtitle files (D-554):** the review files from reading picture subtitles into text are no longer kept; "forced" and "SDH" (for hard-of-hearing viewers) are not in the names; the `.mks` copy and the crop-adjusted `.sup` are published. Is each right?
9. **`o.m4a` on `wip`:** may it be removed?
10. **86 old branches:** a script to delete them was awaiting approval. It was not found at its recorded place, `/private/tmp/claude-501/s/905453578315/scratchpad/branchaudit/delete-branches.zsh`, on 26 December. A fresh list would be needed. GitHub holds 138 branches.
11. **Carried over, not checked again:** a pull request for the FFmpeg-complete branch `internal-only-licence-status`; the plan in MeedyaSuite-tools #39.

## Open issues to know about

| Issue | What is left |
|---|---|
| #717, #719 | Smaller review findings: reading and queue; Look Up and join |
| #720 | Subtitle naming: untested cases, and three small known oddities |
| #721 | D-558 is built; waits for review |
| #718 | A join followed by a library package may still rewrite the file twice |
| #711 | libplacebo (needed to convert Dolby Vision profile 5) is not in the Plus FFmpeg |
| #712 | Built in `ed0b7d2e`; not tried on a Mac without developer tools |
| #713 | A clip that starts on a picture needing earlier ones cannot be measured for HDR |
| #714 | Fixed in `23369d65`; still open |
| #715 | Jobs queued in build 98 still replace their originals after updating; needs a release note |
| #716 | HDR10+ for a Dolby Vision profile 7 file takes two passes |
| #568 | Library publishing: tests that failed once when run together |
| #676 | Test builds take the wrong FFmpeg by default (next section) |

Pull request #573 (security automation for `alpha`) is open. 450 issues are open; many are built and waiting for a published build (D-473).

## Building: traps that cost time

- **Tool inputs for a test build (recipe, checked 27 Dec 2026).** All paths are in the main checkout's `build/tool-builds/` unless stated. Scratch folders may be cleared by a restart, so check each input exists first.
  - `MEEDYA_MEDIAINFO_BUILD` = `mi79`; `MEEDYA_IAMFDEC_BUILD` = `iamfdec-out`.
  - `MEEDYA_FFMPEG_LGPL_BUILD` = `b90-inputs-20261217/ffmpeg-lgpl-9.1-macos-arm64` (the app's own LGPL FFmpeg; `tools/check_ffmpeg_lgpl.zsh` must pass).
  - `MEEDYA_ANALYSIS_HELPER_BUILD` = `b90-inputs-20261217/meedya-analysis-block`; `MEEDYA_ANALYSIS_HELPER_NOTICES` = `b90-inputs-20261217/helper-notices`.
  - `MEEDYA_FDK_BUILD` = a folder holding `ffmpeg-fdk`, `ffprobe-fdk` and `FDK Licenses` of the FULL private Plus FFmpeg 9.1 (every component, zscale, libfdk_aac). NOT `fdk/` (old, ffmpeg only) and NOT `b90-inputs-20261217/fdk-new` (older FDK-only pair). If the full pair is gone from scratch, recover it by copying (never moving) `ffmpeg-fdk`, `ffprobe-fdk` (in `Contents/MacOS`) and `FDK Licenses` (in `Contents/Resources`) out of the previous test build's Plus app, `build/test/MeedyaMuxerPlus.app`. For build 110 the folder was `fdkenv110` in the session scratch folder; its two programs have the same sha256 as the installed Plus app's (`ffmpeg-fdk` 0f7142f6..., `ffprobe-fdk` d3c7456f...). Check with `-encoders | grep fdk` and `-filters | grep zscale`.
- **Making a test build:** run `tools/make_test_build.zsh` from a clean worktree. It moves the previous apps to `build/test/build<N>/`.
- **The FFmpeg trap (#676, fixed in b111):** `tools/make_test_build.zsh` uses `MEEDYA_FDK_BUILD` from the environment, else `build/tool-builds/plus-ffmpeg-full`. Before building anything it checks the folder (`tools/fdk_folder_check.zsh`): `ffmpeg-fdk` and `ffprobe-fdk` (directly inside it or in `bin/`), `FDK Licenses`, and libdvdcss in `ffmpeg-fdk` (D-508). A missing piece stops the run at once with a plain message. `BuildApp.command` now accepts the `bin/` layout, so the full build folder can be used as it is.
- **The full FFmpeg exists only inside worktrees**, for example `.claude/worktrees/b97-test/build/tool-builds/plus-ffmpeg-full`. It is not in the main checkout. Copy it there before anybody removes a worktree, or it must be rebuilt with `tools/build-plus-ffmpeg.zsh`.
- **Notarisation profile:** `MWBMPartners-Notary` sometimes vanishes from the keychain (reported). The only allowed test is `xcrun notarytool history --keychain-profile MWBMPartners-Notary`. If it fails, the owner runs `xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <their Apple ID> --team-id Y5XK559SV9`. Never read, ask for or type the password.
- **Check Swift with the real build options:** `tests/real_app_compile_check.zsh`. A plain type check misses errors; one stopped build 102 (`d57d3e9f`).
- **A new Python module** must be added to the copy list in `BuildApp.command`; `tests/test_build_module_list.py` checks this.
- **A new Swift file** must be added to the compile list in `BuildApp.command` and to `APP_FILES` in `tests/swift_source.py`.
- **Never run Python from inside a signed app without `python3 -B`** (or `PYTHONDONTWRITEBYTECODE=1`). It leaves a `__pycache__` folder, which breaks the signature. This happened to build 109 and was put right (reported); no such folder is there now.
- **Check a builder's report yourself:** run `spctl`, `stapler` and read `CFBundleVersion` on the finished apps.
- **No automatic checks run on `b110-int`.** The GitHub workflows are only on `main`.

## Next steps

1. Read the suite result, then follow "Resume here".
2. The owner tries build 110, then answers the questions above.
3. Get the Codex review of `b110-int`, starting with the join and PCM changes (D-560 to D-582).
4. Bring `b110-int` into `wip`, once question 9 is answered.
5. Publish only when the owner asks for that build.

## Rules and standards

- Decisions: `docs/decisions/README.md` (highest is D-582). Search it before asking anything.
- Project rules: `.claude/CLAUDE.md`. File map: `docs/LAYOUT.md`. Plans: `docs/plans/`. Tracker: GitHub issues on MeedyaSuite/MeedyaMuxer.
- The repository has no `.llm-rules/` copy of the shared rules yet (rule A13.6).
- **Standards that apply:** B1 comments, B2 testing, B4 security, B5 privacy, B6 accessibility, B9 Swift and Apple, B11 automated checks, B12 releases, B14 licences. The worker is Python, which has no standard of its own.
- **Not applicable:** B3 web, B7 PHP, B8 databases, B10 Rust, B13 live services.

- Branch b113-fix-layout, review fixes (D-606, issues #749 and #747): network drives are now repaired (original set aside until the final file is re-checked), the working folder is removed even when an ExFAT paired file vanishes, change time and creation date handled, sheet free-space rule matches the worker, plain wording. Not done: iCloud Desktop/Documents detection (M3), hostile time table memory, `source_problem` nit. NOT RUN: a real NAS, a real ExFAT image, Codex review of this commit, the full suite.
- D-609 (28 Dec 2026, not reviewed): network-drive swap now looks at the drive after any error (`_where_original`, `_put_back`), names a hidden original (`.meedya-layout-original-<hex>--<film name>`; `leftovers` reports, never deletes), WebDAV total 0 = unknown, old-order/damage wording, `old order` in `LayoutFix.codeWords`. Not done (reviewer findings 4, 8, 9). NOT RUN: a real NAS or drop-out, Codex review, full suite, build.
