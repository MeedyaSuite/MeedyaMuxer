# Handoff

Current state only, overwritten each time. Written for any model or tool
picking the project up cold: read [plans/resume-guide.md](plans/resume-guide.md)
next. Last refreshed 3 December 2026 (after the R9 re-check fixes).

- **Branch:** `feature/audio-formats`, worktree `../MacRemuxHelper-apac`,
  pushed; HEAD is the newest commit of `git log`. `main` is at `5327eff` and
  has the APAC fault; PR #61 (that refusal only) awaits the owner.
- **Release candidate:** v0.20.0 build 66 from `669f169` (built 2 December 2026,
  on top of `477dbab`), in the main checkout's `build/release/`: signed with the
  hardened runtime, notarised (Apple accepted it, submission
  `ec68466f-6c30-4fb0-aafd-1f1df339d55c`) and stapled; not through the final
  review, not published, no tag. ZIP SHA-256
  `212fb14f4ebd05aeab1d5607e0d8310f0b542800f17bd3ad61be12dd64c9dcfd`.
  Fresh-unpack checks passed (codesign, spctl, stapler, no FDK, MKVToolNix 103.0
  with an empty environment, `--setup-tools`, two-clip join); bundled Qt Core
  is 6.11.1 (#199). Build 65 is in `build/release/previous-0.20.0-65/`.
  Later work needs a new build (run plan section 7, D-095, D-098).
- **Reviewed:** everything up to `34e298b`, R13, R14, R17.
- **Built, not yet reviewed:** P10 to P38, B1 to B8, R18 and R19-A fixes,
  P1-A, P2-A, P1-C, P2-B (loss notice and companions, #217 to #219, design in
  [plans/ux-design-217-219.md](plans/ux-design-217-219.md)), shape work
  (frozen, gaps in #215).
- **R9 part A and B fixes (#224, 3 December 2026):** osascript values after
  `--`; shared `.plexmatch` merge; spliced part names; attachment values in
  a JSON options file; lossless folder names; old `.meedya-job-*` folders
  named, never deleted; backslash caption message; fra/fre language
  match; FLAC from MKVToolNix joins; unstated MKV colour saves as MP4;
  keeps-all runs each format's refusals; run token for the stopped-job line;
  clearer refusals. Tests: `tests/test_review_r9a.py`.
- **R9 re-check fixes (#224):** all 20 two-code languages (`9dc0891`); no MKV
  offered for clips of two shapes (`ac3312f`); U+2028/2029/0085 escaped and
  failure text cleaned (`d43ac63`). Tests: `tests/test_review_r9c.py`.
- **Tests:** part A, full suite 1161 tests OK at `1b85977`. After the re-check
  fixes: full suite 1181 tests OK (1 skipped) at `9b6cb1b`. Swift is only
  type-checked; no app launch, no playback.
- **Next:** (1) Opus review of the R9 re-check fixes. (2) Opus review of R19-A and
  B6 to B8. (3) Left of #215 and Auro-3D (#153, #216). (4) P3-B, P3-A, P1-B,
  P3-C of the design. (5) Build 66 with notarisation (P41). No tag, upload,
  PR or merge without the owner.
- **Waits on the owner:** the Auro-3D sample path; listening in other players
  (#189); a real spatial file (#194); checks in #196; questions #126, #147,
  #179, #180; confirming the MKVToolNix signer pin (D-106); merging PR #61
  and the branch; worktree cleanup proposals.
- **Tracker:** the issues are the record; nothing is closed until the owner
  closes at release. Open: #207 to #224. Cross-repository issues
  (shape and AFD signals): MeedyaSuite-specs #10, MeedyaPlayer #42,
  NetPLAYERapp #236 and #237, MeedyaConverter #562, MeedyaDL #1550,
  MeedyaManager #274, MeedyaSuite-core #137, MeedyaDB #7. Immersive-format
  tag: specs #9, core #136, MeedyaDB #6, Converter #561, Player #41,
  Manager #273.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md),
  [plans/run-plan.md](plans/run-plan.md), [decisions/README.md](decisions/README.md),
  [PROJECT_PLAN.md](PROJECT_PLAN.md) (last section), [USER_GUIDE.md](USER_GUIDE.md).
