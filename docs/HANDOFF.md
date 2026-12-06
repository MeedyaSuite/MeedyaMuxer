# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 6 December 2026.

- **Branch `fix/ffmpeg-91`** (from `feature/remux-trim` at `75e688b`), pushed, **not yet reviewed**, no PR. Makes
  MeedyaMuxer work with FFmpeg 9.0.x and 9.1 (#361, tracking #362; plan and measurements in
  [plans/ffmpeg-91.md](plans/ffmpeg-91.md)). Landed: join check compares the played length of a section's last sound
  packet (D-201); remux into MP4/MOV writes back an AC-3 end trim FFmpeg drops, or says it could not (#365); test
  helpers and expectations that relied on FFmpeg 9.0 faults now accept the correct 9.1 behaviour (groups C to G) and
  uneven sound lengths are made on purpose (group B); the FFmpeg version is named in the Run Log and Set Up Tools, with
  a notice (never a block) for a version newer than `NEWEST_TESTED` in `src/ffmpeg_choice.py` (D-200); tests can run
  against another FFmpeg with `tools/test-with-ffmpeg.zsh DIR [modules]` (`MEEDYA_FFMPEG_DIR`).
- **Left open (tracker, not built):** A8 (#366: join plays up to one packet of end padding at each join; needs per-section
  edits for AC-3), A2 (#363: FFmpeg route and MP4 text subtitles), A6 (#364: join_speed "aud" test fails on 9.1).
- **Needs an Opus review:** the join check change (`same_played_length` in `verify_join_packets`, D-201) and the end-trim
  write-back (`restore_end_trims`, `mp4_edits.carry_edits` use). Neither was reviewed by anyone but the builder.
- **Tests:** per-module results on both FFmpeg builds and the full-suite count are in #362; see its last comment.
- **Other branches:** `feature/remux-trim` (build 72 work: optional Trim in Remux, D-154 to D-158, not yet reviewed);
  `fix/join-space-and-output-names` (not yet reviewed, merged into `main` by PR #329); newest published build is
  v0.23.0 build 71 (`0769fb5`, notarised, release `v0.23.0-build71`).
- **Waits on the owner:** whether FFmpeg should later be bundled (separate question, not decided); the click-throughs and
  deletions listed in the tracker (#299, #302, #303, #295, #253, #275, #286, #196, #283); any final release or tag.
- **Settled, not open:** D-001 to D-158 and D-200, D-201 in [decisions/README.md](decisions/README.md); search it before
  asking the owner.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is the
  release procedure), [decisions/README.md](decisions/README.md), [USER_GUIDE.md](USER_GUIDE.md).
