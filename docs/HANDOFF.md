# Handoff (current state only; overwritten, not appended)

Written 26 December 2026, 09:55. "Reported" means an earlier session said so and it was not checked again for this page.

## Summary

- **Newest internal test build: 109** (version 0.38.0), normal app and private Plus copy, in the main checkout's `build/test/` (git ignores it). Both are signed and notarised (Apple has checked and approved them): `spctl`, `stapler` and `codesign` all accepted them on 26 December. **What the app does in build 109 is NOT YET VERIFIED.**
- **Its code:** `b102-build` at `ca329a57`. The build itself is branch `b109-test-build`, commit `8d9636c5`, which adds only the build number.
- **Newest published build: 88** (0.36.1), an alpha pre-release. Nothing after 88 has been published, tagged or merged into a protected branch.
- **Test suite on `ca329a57`:** 5459 tests OK, 5 skipped, no failures (worktree `.claude/worktrees/b109-suite`).
- **Next:** the owner tries build 109; then an Opus review.
- **Waiting on the owner:** the questions below, and any publishing.
- **Main AI tool:** Claude Code. **WIP branch:** `wip`.

## Resume here (written 26 December 2026; the weekly usage limit resets at 15:00 that day)

If the session stops, a fresh session picks up from this list, in order:

1. **Build 109 test suite: DONE 26 Dec, 5459 tests OK, 5 skipped, no failures** (`ca329a57`, log `/private/tmp/claude-501/s/905453578315/scratchpad/fix-tests/full16.log`, worktree `.claude/worktrees/b109-suite`). Nothing more to do. The 5 skips are the same as for build 108 (no Apple decode check installed; the FFmpeg has zscale so two HDR tests do not apply; two need MEEDYA_3D_SAMPLE). Run it with `tools/run-all-tests.zsh` from a worktree. The scratch folder `/var/folders/ck/c5mdw9x57jn_73h0djsq7crc0000gn/T/meedya-all-tests.5woLCU` is for the owner to remove.
2. **Sibling-project posting (D-306): DONE 26 Dec.** Each of MeedyaConverter (#578), MeedyaSuite-core (#160), MeedyaPlayer (#48), MeedyaManager (#309), NetPLAYERapp (#243), MeedyaDL (#1639) and MeedyaSubtitler (#28) has a new issue and a `learnings-from-muxer` branch with `docs/notes/learnings-from-meedyamuxer.md`; 15 existing issues got a comment (list at the end of `docs/notes/learnings-for-the-meedyasuite.md`). Nothing merged or reviewed. MeedyaSubtitler #28 overlaps its earlier #26 (OCR only); delete #28 if the owner wants one. Nothing more to do unless the owner asks.
3. **Owner's two findings from build 108 (26 Dec), both fixed and in build 109, not yet tried by the owner:**
   - A one-chapter file whose chapter starts late failed the chapter check (D-558, branch `b109-chapterfix`, issue #721).
   - The package made `<name>-folder.jpg` and `<name>.jpg`; the owner chose plain `folder.jpg` only (D-559, branch `b109-foldername`, issue #568). Old copies in folders already published are cleaned only when that title's earlier manifest lists them.
4. **Not yet done:** an Opus review of the last fixes (D-557, D-558, D-559); the Codex cross-review (A6) has never been done; real windows and real HDR/Dolby Vision files have not been tried; `README.md` still says build 70 is newest.
5. **Notary:** if a build stops at "profile not found", the owner re-creates the profile themselves (see "Building: traps"). Never touch credentials.
6. **Branches:** this page lives on `b109-handoff`; it is merged into `b102-build` so a session reading `b102-build` sees it. `wip` in the main checkout is far behind (see below).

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
| WIP branch | `wip`, checked out in the main checkout, at `583af1ce`. It is far behind: 362 commits of `b102-build` are not in it |
| Integration branch (all current work) | `b102-build` at `ca329a57`, pushed |
| This page and the suite notes | `b109-handoff`, cut from `ca329a57` |
| Older test builds | `build/test/build97` to `build100`, `build102` to `build105`, `build107`, `build108` |

- `wip` has two commits that `b102-build` lacks: `7adea2b1` (an old handoff) and `583af1ce`, which added a 235 KB sound file, `o.m4a`, at the top of the repository. It looks like a stray; nobody has confirmed that.
- Missing build numbers: 94 was never made; 101 was replaced in place by the script as it was then; 106 stopped before notarisation and was never placed.
- Build 105 is broken: `subtitle_files.py` was not copied into the app, so its worker (the Python program that does the media work) could not load. Do not test with it.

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

- **Making a test build:** run `tools/make_test_build.zsh` from a clean worktree. It moves the previous apps to `build/test/build<N>/`.
- **The FFmpeg trap (#676):** the script defaults to an old FFmpeg with few components. Set `MEEDYA_FDK_BUILD` to a folder holding `ffmpeg-fdk`, `ffprobe-fdk` and `FDK Licenses` directly inside it. The full build keeps the two programs in `bin/`, so copy them up one level first.
- **The full FFmpeg exists only inside worktrees**, for example `.claude/worktrees/b97-test/build/tool-builds/plus-ffmpeg-full`. It is not in the main checkout. Copy it there before anybody removes a worktree, or it must be rebuilt with `tools/build-plus-ffmpeg.zsh`.
- **Notarisation profile:** `MWBMPartners-Notary` sometimes vanishes from the keychain (reported). The only allowed test is `xcrun notarytool history --keychain-profile MWBMPartners-Notary`. If it fails, the owner runs `xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <their Apple ID> --team-id Y5XK559SV9`. Never read, ask for or type the password.
- **Check Swift with the real build options:** `tests/real_app_compile_check.zsh`. A plain type check misses errors; one stopped build 102 (`d57d3e9f`).
- **A new Python module** must be added to the copy list in `BuildApp.command`; `tests/test_build_module_list.py` checks this.
- **A new Swift file** must be added to the compile list in `BuildApp.command` and to `APP_FILES` in `tests/swift_source.py`.
- **Never run Python from inside a signed app without `python3 -B`** (or `PYTHONDONTWRITEBYTECODE=1`). It leaves a `__pycache__` folder, which breaks the signature. This happened to build 109 and was put right (reported); no such folder is there now.
- **Check a builder's report yourself:** run `spctl`, `stapler` and read `CFBundleVersion` on the finished apps.
- **No automatic checks run on `b102-build`.** The GitHub workflows are only on `main`.

## Next steps

1. Read the build 109 suite result. The log is `/private/tmp/claude-501/s/905453578315/scratchpad/fix-tests/full16.log`, which a restart may remove; if so, run `tools/run-all-tests.zsh` again on `ca329a57`.
2. The owner tries build 109: a library package, a late chapter, a join of clips that differ, and Look Up & Tag.
3. Get the Codex review of `b102-build`, starting with D-553 to D-559 because they move and replace files.
4. Bring `b102-build` into `wip`, once question 9 is answered.
5. Publish only when the owner asks for that build.
6. Pass the lessons on to the other products: `docs/notes/learnings-for-the-meedyasuite.md` (D-306).
7. Correct the "State" paragraph of `README.md`, which still names build 70 as the newest.
8. The owner removes leftover scratch folders by hand. The worktrees take 16 GB; the disk has 138 GB free.

## Rules and standards

- Decisions: `docs/decisions/README.md` (highest is D-559). Search it before asking anything.
- Project rules: `.claude/CLAUDE.md`. File map: `docs/LAYOUT.md`. Plans: `docs/plans/`. Tracker: GitHub issues on MeedyaSuite/MeedyaMuxer.
- The repository has no `.llm-rules/` copy of the shared rules yet (rule A13.6).
- **Standards that apply:** B1 comments, B2 testing, B4 security, B5 privacy, B6 accessibility, B9 Swift and Apple, B11 automated checks, B12 releases, B14 licences. The worker is Python, which has no standard of its own.
- **Not applicable:** B3 web, B7 PHP, B8 databases, B10 Rust, B13 live services.
