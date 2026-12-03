# Handoff

Current state only, overwritten each time. Written for any model or tool
picking the project up cold: read [plans/resume-guide.md](plans/resume-guide.md)
next. Last refreshed 3 December 2026 (chapter editor C0 to C8 built, with worker review fixes).

- **Branch:** `feature/audio-formats`, worktree `../MacRemuxHelper-apac`,
  pushed; HEAD is the newest commit of `git log`. `main` is at `5327eff` and
  has the APAC fault; PR #61 (that refusal only) awaits the owner.
- **Release candidate:** v0.20.0 build 66 from `669f169`, in the main checkout's
  `build/release/`: signed, hardened runtime, notarised (submission
  `ec68466f-6c30-4fb0-aafd-1f1df339d55c`), stapled; not through the final
  review, not published, no tag. ZIP SHA-256
  `212fb14f4ebd05aeab1d5607e0d8310f0b542800f17bd3ad61be12dd64c9dcfd`.
  Fresh-unpack checks passed; bundled Qt Core is 6.11.1 (#199; 104.0 brings
  6.11.2, Q1). Build 65 is in `build/release/previous-0.20.0-65/`. Later work
  needs a new build (run plan section 7, D-095, D-098).
- **Reviewed:** everything up to `34e298b`, R13, R14, R17.
- **Built, not yet reviewed:** chapter editor C0 to C8 (below), P10 to P38, B1 to B8, R18 and R19-A fixes,
  P1-A, P2-A, P1-C, P2-B (#217 to #219, design in
  [plans/ux-design-217-219.md](plans/ux-design-217-219.md)), shape work
  (frozen, gaps in #215), R9 part A, B and re-check fixes (#224; tests
  `tests/test_review_r9a.py`, `tests/test_review_r9c.py`).
- **Tests:** at `7c9e897` (3 December 2026) every test file was run one at a time with scratch HOME and TMPDIR:
  100 files, 1341 tests, all OK (some skipped where a tool or encoder is missing). `test_timed_text.py` only imports
  with `PYTHONPATH=src` when run alone (a missing path line in that file, not new). A single `discover` run was not
  repeated. Swift is only type-checked; no app launch, no playback.
- **Next:** (1) Opus review of the R9 re-check fixes. (2) Opus review of R19-A and
  B6 to B8. (3) Left of #215 and Auro-3D (#153, #216). (4) P3-B, P3-A, P1-B,
  P3-C of the design. (5) Build 66 with notarisation (P41). (6) Plan
  [plans/chapter-editor-and-release-items.md](plans/chapter-editor-and-release-items.md):
  owner answers of 2 December 2026: Q1 = move to MKVToolNix 104.0 (D-118),
  Q2 = no FDK offer (D-117, K1 and K2 not built). Q1 is built (pin 104.0, Qt 6.11.2, Qt symbols check) and F1-F3 are built (web-optimised MP4/MOV, `make_fast_start`, `src/web_optimised.py`, the setting; D-116); both not yet reviewed, F needs its own Opus review (writes indexes); the first review found S1 (attributes lost on replace) and S2 (offsets other than chunk tables), both fixed and tested; open issues for the rest: #235 (reserve not used by in-place edits), #236 (`_digest_tracks` cost), #237 (library tab layout check earlier than the old message). Other writers checked: `replace_verified_source` fixed the same way; `picture_shapes` only rewrites staged files. Order: Opus review of F, then the chapter editor (D-119 to D-121). **Worker side C0 to C5 is built** (3 December 2026, not yet reviewed; C3 and C4 each need their own Opus review, they replace files and write indexes): `src/chapters.py`, `chapter_files.py`, `chapter_save.py`, `chapter_mp4.py`, commands `--read-chapters`, `--check-chapters`, `--import-chapters`, `--export-chapters`, `--modify-chapters`, `--save-chapters`, job field `chapters` on a remux job; contract in `docs/PROJECT_PLAN.md` (last section); deferrals #241 to #246. **C6 to C8 are built (3 December 2026, not yet reviewed, window never clicked):** `src/ChapterModel.swift`, `ChapterEditor.swift`, `ChapterPlayer.swift`, entry points in Metadata and Remuxing, guide topic, README, PROJECT_PLAN; contract test `tests/test_chapter_editor_contract.py`; human click-through list in #253. The Opus review of the worker side found three serious faults, fixed with tests (32 language codes crashed saves; MP3 and FLAC saves dropped tags and blocks, now `src/chapter_sound.py` writes only the chapter frames or comments; a chapter-language track in MP4 was deleted, now the save refuses) and smaller ones; deferrals #247 to #252. **Next: Opus review of C6 and C7 and the worker fixes, the owner's click-through (#253), then R-final, then P42 (v0.21.0).** After the next release build, the owner wants the project documentation brought fully up to date and the surplus worktrees cleaned up or merged: the lead does it, with a dry run, each worktree clean and fully pushed, nothing lost (candidates: MacRemuxHelper-hdr-merge, MacRemuxHelper-apac-main after PR #61; keep MacRemuxHelper-swift-port and this worktree). Issues #225 to #234. No tag, upload, PR or merge
  without the owner.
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
