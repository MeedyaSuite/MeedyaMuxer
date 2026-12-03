# Handoff

Current state only, overwritten each time. Written for any model or tool
picking the project up cold: read [plans/resume-guide.md](plans/resume-guide.md)
next. Last refreshed 3 December 2026 (picture review fixes, not yet reviewed).

- **Branch:** `feature/audio-formats`, worktree `../MacRemuxHelper-apac`,
  pushed; HEAD is the newest commit of `git log`. `main` is at `5327eff` and
  has the APAC fault; PR #61 (that refusal only) awaits the owner.
- **Release candidate:** v0.21.0 build 68 (build ID `20261203-180306`, from
  `a195d77`), in the main checkout's `build/release/`: signed, hardened
  runtime, notarised (submission `24e7dc37-8cd9-4063-8619-ce760a1f4104`,
  Accepted), stapled; not through the final review; published 3 December 2026 as the GitHub pre-release v0.21.0-build68 (D-134, tag on `a195d77`, asset SHA-256 checked).
  ZIP SHA-256 `9ab3cbb7fa2244444f49a9a1e49df159c0b2ca178bcd6b5e730f78a72b594061`
  (re-made from the stapled app). Fresh-unpack checks passed: codesign deep
  strict, spctl "Notarized Developer ID", stapler validate, version and build
  ID, ImagePrepare with hardened runtime, bundled MKVToolNix 104.0 under
  `env -i`, `--setup-tools`, two-clip join (moov before mdat).
  Build 67 (notarised, `3f6ab202-3a92-4602-ac51-5543a558df1f`) is in
  `build/release/previous-0.21.0-67/`; build 66 in `previous-0.20.0-66/`.
  Later work needs a new build (run plan section 7, D-095, D-098).
- **Reviewed:** everything up to `34e298b`, R13, R14, R17.
- **Built, not yet reviewed:** chapter editor C0 to C8 (below), P10 to P38, B1 to B8, R18 and R19-A fixes,
  P1-A, P2-A, P1-C, P2-B (#217 to #219, design in
  [plans/ux-design-217-219.md](plans/ux-design-217-219.md)), shape work
  (frozen, gaps in #215), R9 part A, B and re-check fixes (#224; tests
  `tests/test_review_r9a.py`, `tests/test_review_r9c.py`).
- **Tests:** at `f06bdbe` one `discover` run (scratch HOME and TMPDIR, `PYTHONPATH=src`) passed: 1369 tests OK, 4 skipped,
  42 minutes. After the review fixes below the same run gave 1386 tests, OK, 3 skipped, 46 minutes (run plan, last entry). Swift is only type-checked plus two window-less
  harnesses (`tests/chapter_editor_check.swift`, `tests/chapter_session_check.swift`); no app launch, no playback.
- **Chapter editor status (3 December 2026):** worker side C0 to C5 and window C6 to C8 are built, **not yet reviewed
  again after the fixes**; the window was never clicked (human list: #253). The Opus review of `f06bdbe` found four
  serious faults, now fixed with tests that fail on the old code: Undo after closing a tab crashed (one undo list per
  tab now, cleared on close); edits during a save were thrown away (the list is locked while saving or checking, a reread
  keeps newer edits); MP3 pictures and links went to the wrong chapter (they follow the chapter's CHAP frame id, copies
  and non-MP3 outputs are listed as losses); an MP3 with no tag could not get chapters (fixed). Small fixes in the same
  round: quit asks about unsaved chapters, bulk-change numbers and UIDs checked, U+2028/2029 refused, edited remux
  output staged in a swept folder, staging cleanup leaves the published file's mode alone, FLAC with a leading ID3 tag,
  900 KB guard on the remux job's chapter list (type-checked only), a CHAP frame FFmpeg cannot read refuses the save.
  Second round (Opus re-check, commits `ccc5a51` and the one after it, not yet reviewed): (a) a new chapter with no
  frame id no longer takes a deleted chapter's picture and link (the same-millisecond fallback is only for callers that
  track no ids at all), and a copied chapter loses its frame id; (b) only a save or the check before using the list
  blocks quitting or closing; the alert says what is running and offers Quit Anyway (stops the helper, waits up to 5
  seconds; a save holds back the stop during its swap-in step, so the file ends as it was or fully saved), and a tab
  that is only reading can be closed (its read is stopped). Focused tests after these commits passed
  (`test_chapters_sound_review`, `test_chapter_editor_session`, `test_chapter_editor_contract`, swiftc type-check of
  the app sources); the full suite was not re-run (1386 OK, 3 skipped was at `c69e167`). Smaller items filed: #257 to #264.
  Open from the first review: #254 (picture numbers copied between files), #255 (output format changed after Use These
  Chapters), #256 (yue and hbs are not ISO 639-2; MKVToolNix 103.0 accepts both). Earlier deferrals #241 to #252.
- **Chapter pictures and language tags (3 December 2026, plan [plans/chapter-pictures-and-language-tags.md](plans/chapter-pictures-and-language-tags.md), issues #266 to #278, D-123 to D-128):** all packages built; the Opus review (1477 tests, 1 failure) found seven serious faults, all fixed in commits `0e6a373` to `998b614` with tests that fail on the old code: build copy list missed `chapter_pictures.py`; PNG pictures and pictures over 2 MB are kept byte for byte; exact frame grabs when the timeline does not start at 0; remux with chapter pictures plus cover art; the web-optimised setting reaches the chapter helper; HDR with automatic pictures is predicted and saved without them; MP3 2.4 to 2.3 saves only the agreed loss (dates keep year, day, time). Smaller items fixed too. **Full suite at `998b614`: 1499 tests OK, 3 skipped, 33 minutes.** Not tested: the windows (#275), HEIC and wide-colour PNG (#277), the HDR grab path with a tone-mapping FFmpeg, the three Swift fixes that need a running helper (picture jobs by UID, first-frame merge, Use Frame source check). Open: #278 (frame time against the timeline origin, needs a measured check). Next: Opus re-check of these fixes, then the click-through #275.
- **Chapter pictures second re-check fixes (3 December 2026, commits after `2fd2f67`, not yet reviewed):** (A) saving audio as M4A now puts the chapter pictures back (M4A, M4B, MP4, MOV and M4V sources); MP3, FLAC and Ogg list them as left out before and after saving (MP3 does not carry them from an MP4-family source). (B) A file whose chapter pictures are PNG takes new automatic and grabbed pictures as PNG, a chosen JPEG is made PNG at save, and the check reports the same plan (`chapter_pictures.format_plan`). (C) Frames that cannot be taken exactly (B-frame MP4, no edit list): the check says so and the save goes ahead without automatic pictures, listing them (an error only if some chapters already have pictures). The reader limit for a kept picture now equals `MAX_KEPT_BYTES`. Tests in `tests/test_chapter_pictures_audio_formats.py`; focused run of every `test_chapter_pictures_*` module plus `test_audio_export`, chapter editor session, contract and MP3 tag loss: OK. Full suite not re-run (1499 OK, 3 skipped at `998b614`). Open: #279 (MP3 PNG pictures not shown in the editor). The size cap is now built (next bullet).
- **Picture limits and conversion (3 December 2026, plan [plans/image-limits-and-conversion.md](plans/image-limits-and-conversion.md) section 14, issues #280 to #286, D-129 to D-133, built by Sonnet, not yet reviewed):** cover 5000 and chapter 2160 pixels on the longest side (settings only lower), seven accepted formats, `ImagePrepare` helper (own process, 141 MB peak for a 16000 px PNG against 1250 MB before), `svg_clean.py`, covers converted and listed for MP4 and MOV, FLAC and OGG keep covers, Settings, Pictures, Remove Black Bars. Not tested: windows (#286), macOS 13 (#283).
- **Picture review fixes (3 December 2026, commits `ede508d`, `3931f4d`, `1e7fe35`, not yet reviewed):** two Opus reviews of the picture work found problems, fixed with tests that fail on the old code (proved per test against a scratch copy of the old source). SVG (`tests/test_svg_security_review.py`): `xml:id`/`xml:href`/`xml:base` dropped; one work budget for use, mask, pattern, clip, marker, filter and feImage; 48 million total embedded pixels; linear scanners and a 20 s cleaner limit; text re-checked after every removal; tref, cursor, font-face-uri, color-profile, handler and outside DOCTYPEs refused (the standard W3C SVG DOCTYPE is let through, #288); the helper ends itself above a memory ceiling and the launcher watches from outside, because macOS does not enforce RLIMIT_AS (#289). Picture rules (`tests/test_image_review_fixes.py`): the poster is judged as a cover only for MP4 and MOV; queue-inspect gets the picture settings; an unreadable carried cover is left out of FLAC, OGG and M4A exports and listed (before and during the job); an M4A export converts a GIF cover after approval; helper sha256 checked; JPEG trailing bytes dropped; empty file is damaged; OGG keeps the picture type; wording. `test_join_speed` and `test_trim_player` now run on Python 3.9. Open: #287 (MP3 from an MKA with a leading Info frame fails verification), #290. Tests: 307 focused OK on Python 3.9.6 and 3.15; full `discover` on 3.9.6: 1671 OK, 3 skipped. Not tested: windows, macOS 13. **Next:** Opus review of these fixes, then the rest of IL1 to IL7, click-through #286.
- **SVG cleaner bypass fixes (3 December 2026, one commit after `2bcb0f8`, not yet reviewed):** the Opus re-check found no serious problem (CoreSVG fetched nothing in any run) and five small gaps, now closed with `tests/test_svg_cleaner_bypasses.py` (failed on the old source, passes now): dotted capital I shifting the `url(` search, a string broken by a new line, `URL(#x)` in the work budget, style sheets applying a mask, clip path, filter, pattern or marker (now refused), a DOCTYPE matched by prefix (now the two whole W3C identifiers; #288 resolved), and the cleaner's time limit (now per thread). The helper's memory comment now says the launcher's outside check is the one relied on. Full suite last run at `2bcb0f8`: 1671 OK, 3 skipped (`/usr/bin/python3` 3.9.6), before this fix; not re-run after it (the release builder will). Focused picture tests pass on 3.9.6 and newer Python.
- **Next:** (1) Opus re-check of the review fixes (commits after `f06bdbe`). (2) Owner's click-through (#253). (3) Opus
  review of R9 re-check fixes, R19-A and B6 to B8; left of #215, Auro-3D (#153, #216); P3-B, P3-A, P1-B, P3-C.
  (4) R-final, then build 66 with notarisation and P42 (v0.21.0). Plan
  [plans/chapter-editor-and-release-items.md](plans/chapter-editor-and-release-items.md): owner answers of 2 December
  2026: Q1 = MKVToolNix 104.0 (D-118, built), Q2 = no FDK offer (D-117). F1-F3 (web-optimised MP4/MOV) built, need
  their own Opus review. Since D-122 (#265, owner 3 Dec) edits of an existing file follow the setting too: chapter saves,
  Metadata Save Changes and title edits make the result fast start when it is on (built, `tests/test_web_optimised_edits.py`,
  not yet reviewed; needs a new build). After the next release build the owner wants documentation brought fully up to date and surplus
  worktrees cleaned up (dry run first; candidates MacRemuxHelper-hdr-merge, MacRemuxHelper-apac-main after PR #61).
  No tag, upload, PR or merge without the owner.
- **Waits on the owner:** the Auro-3D sample path; listening in other players (#189); a real
  spatial file (#194); checks in #196; questions #126, #147, #179, #180;
  merging PR #61 and the branch; worktree
  cleanup proposals.
- **Tracker:** the issues are the record; nothing is closed until the owner
  closes at release. Open: #207 to #234. Cross-repository issues: MeedyaSuite-specs
  #9 and #10, MeedyaPlayer #41 and #42, NetPLAYERapp #236 and #237,
  MeedyaConverter #561 and #562, MeedyaDL #1550, MeedyaManager #273 and #274,
  MeedyaSuite-core #136 and #137, MeedyaDB #6 and #7.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md),
  [plans/run-plan.md](plans/run-plan.md), [decisions/README.md](decisions/README.md),
  [PROJECT_PLAN.md](PROJECT_PLAN.md) (last section), [USER_GUIDE.md](USER_GUIDE.md).
