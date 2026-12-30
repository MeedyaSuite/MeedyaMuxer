# Run plan: known faults, exact joins and the format work (D-048)

**Note (30 December 2026):** the repository is public (D-618). Where this plan calls it private, that was true when it was written.

**Closed:** historical; open work is in GitHub issues.

Status, 1 December 2026: the order of work for the autonomous run that D-048 describes. Written on Opus for builders on Sonnet or Haiku. Nothing below is built unless the package says so. P04 was redesigned after it was built (exact-starts E16); its rework, P04b, is built with open points (#122, #123). The designs live in [exact-starts.md](history/exact-starts.md) and [metadata-and-formats.md](history/metadata-and-formats.md); this file only orders and scopes the work. When the run ends, give this file one terminal line and move it to the history folder. **Changed after review R2 (1 December 2026):** MP4 and MOV joins move to the sound-led layout (exact-starts 4.12, E17); package P04c, next in the queue, replaces P04b's sound edits and level 3; items 1, 2 and 9 of section 2 are amended, and section 3 asks the owner for one viewing check.

Starting point: branch `feature/audio-formats`, HEAD `59a46f2`, 233 tests. Package P01 is being built, partly committed and partly in the working tree. Already built but not yet used by joins: `src/engine/exact_starts.py` and `plan_exact_start` (exact-starts step 1), `src/engine/mp4_edits.py` (step 2) and `src/engine/lossless.py` (step 4).

---

## 1. Rules for every package

1. **One builder changes the tree at a time.** Each package starts from a clean tree at the previous package's commit. Reviews and design sessions only read the tree, so they may run alongside a builder, against a named commit. Their findings become the next package. Their written designs are committed by whoever orchestrates, between packages.
2. **Tiers** (D-202 style rules on this Mac):
   - building: Sonnet at medium effort, or Haiku at medium where the package says so;
   - reviews, diagnoses and design sessions: Opus at high effort;
   - name the model in every brief.
3. **Every package, before its commit:**
   - read the plan sections it names;
   - run `python3 -I -m unittest discover -s tests` (all pass) and `python3 tools/audit-checks/check_decisions_recorded.py`;
   - run `./BuildApp.command` (a normal build, not `--release`) when a Swift file, the guide or a bundled file changed.
4. **Documentation is part of the change.** Correct what the change makes untrue:
   - the topic in `docs/USER_GUIDE.md` (the in-app guide);
   - the section in `docs/PROJECT_PLAN.md`;
   - a new decision record when the package applies a decision, plus its line in `docs/decisions/README.md`;
   - one line in `docs/HANDOFF.md`, which is overwritten, not appended.
5. **Commit and push** to `feature/audio-formats` with "not yet reviewed" in the message. Then comment on every issue the package touches, with the commit, and set its status label. Close an issue only after its review is clean, and add the done label in the same sitting. Anything deferred gets an issue in the same action.
6. **Never touch** the owner's media, Trash, Keychain or preferences. Use generated fixtures only. Do not launch the app or play sound. Run Python from a copy, or with `-B`, so that `src/__pycache__` is not rewritten mid-package.
7. **Stop rules.** A review is clean when no serious problem remains: data loss, security, wrong behaviour a user would meet, or a broken build. Fix those and re-check only the fixes. Smaller findings become issues. If a third round still finds serious problems, stop, say why it is not converging, and shrink the package.
8. **Version numbers** change once, in the release package (P41), not in each package.
8a. **Branches.** One long-lived work branch, `wip`, besides main, alpha, beta and release-candidate; helper branches are short-lived and deleted with their worktrees once merged (D-222, D-223, #380, #381). List branches and worktrees at the start of every session and before every build.
9. **The macOS app's home is `/Applications/MeedyaSuite`** (standing rule, D-140): follow it in any change to installing, building or releasing, and never let a test touch the real `/Applications`.

---

## 2. Settled from the owner's principles (no question needed)

These were settled by applying recorded decisions and the owner's standing principles. They are listed so that they can be checked, not asked.

1. **Sound at join points in MP4 and MOV: the sound-led layout** (#45, exact-starts 4.12, E17; replaces the aligned sound edits of 4.10.5, D-053 to D-055). Sound is never cut at a join: each sound track plays as one run, each section's pictures are placed where their own sound plays, and the earlier section's last picture is held over the end padding and start-up sound between them (0 to 76 ms measured, at most 0.1 s). Video decode times are rebuilt so that every edit has the same decode delay.
   - **Why:** review R2 measured the earlier layout's pictures 17 to 139 ms late against their sound in FFmpeg-based players. The cause is the export's unequal decode delays (E17 a); with the rebuild and the sound-led layout, AVFoundation, FFmpeg by timestamps and FFmpeg as one run are all within 0.05 ms, for AAC (FFmpeg and Apple), AC-3, E-AC-3, PCM and MP3, whole, trimmed and with lead-ins (E17 d). Aligned sound edits also decoded the first sound frame after each trimmed HEVC join wrongly in FFmpeg (E17 e).
   - **Settled from the principles, not asked:** never publish a wrong file; right first time (one rule for every measured codec); sensible (MKV joins already hold the picture in the same way). The owner may overturn it; the alternative keeps pictures tight but lets players that play sound as one run drift 5 to 21 ms per join (exact-starts section 3 point 6).
   - A second sound track that runs longer than the first (for example AAC beside AC-3) gets 4.10.5's aligned edits and notice J; it is in step in Apple's players and those that follow timestamps (E17 f).
2. **When the layout cannot be used** (a clip's sound stops before its pictures, sound the app cannot line up, or a failed check), the join stops before anything is published and suggests MKV (notice I). The plain export is no longer published with notice H: it is the file R2 measured out of step. A lead-in section whose check fails is first retried as a keyframe start (notice E).
2a. **Rulings on other sound in MP4 and MOV joins** (R2 finding 2, #129; all measured in E17 d, none asked):
   - **PCM:** whole and trimmed joins into MOV are allowed under the sound-led layout (in step in all readings). Until P04c lands, nothing changes.
   - **E-AC-3:** allowed, whole and trimmed (in step in all readings).
   - **AC-3:** allowed, whole and trimmed, with no special rule. D-055's half-picture test "with and without 256 samples" goes: AVFoundation's 256-sample earlier reading is in the sources too, so it is a property of the decoder, not of the join; this also removes the guide/log mismatch R2 found.
   - **MP3:** carried through, not refused. The output takes its start skip from the sources' own facts, so the marks MKVToolNix loses do not matter for MP4 and MOV (exact-starts 4.12, "The export's start-offset check"). Three packets are kept before a cut (E17 i). This answers #129's choice between "keep D-055 and give the plain refusal" and "carry MP3 through": carry it through. No stop-gap is built, because P04c is next. AVFoundation lists no MP3 track in these files at all, so Apple's players will not play MP3 sound in MP4 whatever the app does; the guide says so.
   - **`stage_for_append`** keeps staging every codec that declares a start skip (AC-3 needs it; the builder's measurement in #129). R2's suggested AAC-only limit is wrong.
   - **Codecs not measured** (ALAC, FLAC, Opus, Vorbis, TrueHD): joins of two or more sections into MP4 or MOV stop with notice I, as now. An issue is filed to measure them.
3. **HEVC setup data added for MKVToolNix is removed again at the MP4 or MOV export**, when no source carried any of its own. The SEI messages copied from the setup data go too, when no source packet carries SEI of its own (#112). The output then holds the sources' own packets. Apple decodes both forms (E14 e, E16 i). Setup data that a source carried itself is always kept (D-044); where a source also carries its own SEI, the copied SEI stays and the log says why (keep both).
4. **TrueHD cuts (#42)** start each TrueHD track at its first major sync packet at or after the cut. The section's sound starts up to 16 access units (about 13 ms at 48 kHz) after its first picture, as silence, with sync kept by timestamps. Settled by "never lose sync, change nothing unsure": nothing is decoded or invented.
5. **Opus cuts** keep today's rule. The log names the possible late start, and an issue is filed for pre-roll handling. Only AAC was tested (4.10.3). Replaced on 2 December 2026 by D-094 (Opus cuts keep 80 ms of pre-roll in MKV).
6. **D-049 settings**: the three choices go under Settings → Remuxing as "When a recording changes picture shape (MKV)", with Longest-running part as the default (D-049). The same choice is offered for each file and each join when shapes differ.
7. **CodeQL is not used.** Its licence allows only open-source codebases, or a GitHub Advanced Security licence. This repository is private with no licence, and the organisation is on GitHub Free. Other scanners are used instead (section 5).
8. **The release goes to the main checkout's `build/release/`.** The folder holds only the newest build (D-137): the older build's files are replaced when the new ones are copied in, not archived; the GitHub pre-releases are the archive. Before the older build's files are replaced, check it is safe (D-138): it must be published as a GitHub pre-release (`gh release view <tag>`, SHA-256 equal) or be a NOT NOTARISED build the owner agreed to discard; otherwise it stays in `build/release/` under its own file names until published. The folders left in `build/previous/` are unpublished builds that are kept (D-332).
9. **Method for each exact start in MP4 and MOV** (D-050, exact-starts 4.11). Automatic prefers lossless re-compression for HEVC where it can be used and the run is within the limits (250 pictures, 2 GB); otherwise a hidden lead-in; otherwise a keyframe start. MKV keeps D-047. **Amended after E17:** a lead-in is exact in FFmpeg-based players too once P04c's decode-delay rule is in (E17 c), so lead-ins need not be avoided for FFmpeg's sake; VLC 3 still shows a hidden picture (E6). **H.264 with B-frames gets a keyframe start with notice K** until the owner's QuickTime check (section 3), because AVFoundation's reader stalled on 12 of 99 decodes of such lead-in joins (E17 h); the lead-in stays available by choice with the caution shown.
    - **Why:** D-038 asks for the best supported method. E15 measured re-compression in one `hvc1` sample description exact in AVFoundation, FFmpeg (software and VideoToolbox) and VLC 3; a lead-in is exact in AVFoundation and, with the decode-delay rule, FFmpeg, but not in VLC (E6, E17 c).
    - **The user can change it:** a setting in Settings → Joining with a safe default (Automatic), and a per-section choice in the trim player, the same pattern as D-049.
    - The limits are named constants that can be changed later without a new decision.
10. **Not in this run** (D-048 covers faults, exact joins and the format plan; these are neither). They stay open with their reasons:
   - #67 join speed, an enhancement. P07's window reads and P13's space estimate help it, but the rest stays open.
   - Research or owner questions: #2, #30, #31, #35, #39, #47.
   - Enhancements not started: #15, #21, #26, #52, #53.
   - Enhancements partly built: #11, #58, #60, #62 and #63, except the faults in them that a package names.
   - Issues "on main (checks open)", which wait for a person to try them or for a review, not for code.

## 3. Questions for the owner

**No new decision is needed. One viewing check only the owner can do** (it was not possible here, where nothing may be played):

- **Background.** To start a joined section on a frame between keyframes, an MP4 or MOV can keep the few pictures before it in the file and tell players to skip them (a "hidden lead-in"). Nothing is re-encoded. For H.264 video that uses B-frames (most H.264 from cameras, phones and encoders), Apple's video reading engine stalled on about one decode in eight in tests on this Mac, and on a few files more often (E17 h); HEVC and H.264 without B-frames never stalled. A stall may or may not mean a frozen picture in QuickTime Player; that can only be seen by playing.
- **The check.** Play two generated test joins (the P04c builder leaves them in a named folder) in QuickTime Player from start to end, twice each, and say whether the picture ever freezes or stutters at a join.
- **Effect.** If both play smoothly, H.264 B-frame cuts in MP4 and MOV start exactly on the chosen frame (notice K is removed). If either freezes, they keep starting at the keyframe before (a few frames early, as today) and the app says why.
- **Recommendation.** Do the check when convenient; until then the app takes the safe choice (keyframe start), so nothing waits on it.

**Question from P20 (1 December 2026), open:** when a section of a joined video starts on a keyframe in the middle of a clip that stores its pictures out of order (open-group HEVC, common from cameras and encoders), should the app re-compress that section's first second so that VLC, mpv and other FFmpeg-based players show every picture in the right place?
- **Background.** Measured: the first picture of such a section is shown two places early in those players (Apple's players are right); no picture is lost or changed. The cheap cure (marking the keyframe as the start of a new stretch) was tried and makes those players drop the two pictures of the clip before it, so it is ruled out.
- **If yes:** the first second of the section is re-compressed without loss (the pictures are identical; the file bytes for that second differ), which costs encoding time and a little disk space at every such join.
- **If no:** nothing changes: the join stays exactly as the source packets are, with the one early picture in FFmpeg-based players.
- **Recommendation:** no for now (keep packets unchanged, the glitch is one picture), and offer it as a setting later. The same question covers whether a trimmed first clip's recording date and place should be recomputed or dropped; today they are kept and a log line says what they mean.

These are already waiting on the owner and are not asked again:

- D-035 (adjacent sections of one file);
- merging pull request #61 and then the branch;
- the spatial-audio trial (#47, D-018);
- #35 (dialogue level);
- samples the owner offered to find (section 6).

---

## 4. Work packages, in order

Each package gives these fields:

- **Issues** it addresses;
- **Files** it touches;
- **Do**: what to do, or the plan section that says it;
- **Accept**: the acceptance checks;
- **Risk**;
- **Review**: whether an Opus review is required, and in which batch;
- **After**: the packages it depends on;
- **Ships alone**: whether a release could contain it without the packages after it.

### Block A: work in progress

**P01: metadata plan steps 2 and 3 (in progress, builder already started)**
- **Issues:** #85 F11, #80 F6, #79 F5, #78 F4, #91 F17 (committed `93cca7d` to `59a46f2`); #75 F1, #76 F2, #84 F10, #90 F16 (in the working tree).
- **Files:** `src/engine/remux_helper.py`, `src/engine/library_metadata.py`, `src/engine/recording_details.py`, `tests/test_container_faults.py`.
- **Do:** metadata-and-formats E.1 steps 2 and 3, and B.9.
- **Accept:** the matching cases of B.3 to B.6, rerun on generated files, pass; all tests pass.
- **Risk:** low to moderate.
- **Review:** yes, R1.
- **After:** none.
- **Ships alone:** yes.

**R1: Opus review of P01** (from `93cca7d`). It may run while P02 is built. Its fixes form package P01-fix, queued after the package that is running.

### Block B: joins with AAC sound or HEVC, #45 (exact-starts step 2a, section 4.10)

**P02: generated fixtures and the Apple check** (Haiku or Sonnet)
- **State (1 December 2026):** built in `be1a06a`, not reviewed (R2).
- **Issues:** #45, #72 (Apple decoding is not checked), #73.
- **Files:** new `tools/applecheck.swift` (the dump tool of exact-starts 9.8); new `tests/media_fixtures.py` (H.264 + AAC 48 kHz and HEVC + AAC 44.1 kHz clips, 4 s, MP4 and MOV, from `ffmpeg -f lavfi`); new `tests/apple_check.py` (compiles the tool into a temporary folder, skipped when `swiftc` is missing). Also the code that places sound by matching samples, as described at the end of exact-starts 9.8.
- **Do:** test support only; no product change.
- **Accept:** a test that decodes one fixture with AVFoundation and finds every picture and a sound lag of 0.
- **Risk:** low.
- **Review:** no; covered by R2.
- **After:** none.
- **Ships alone:** yes.

**P03: 2a-i, priming, the rule at join points, the extra packet, staging and setup data**
- **State (1 December 2026):** built in `f8655ca`, not reviewed (R2). Acceptance met for 4.10 tests 1 to 3, test 5 for MKV, and the MKVToolNix half of test 4. The other half of test 4 (no setup data left in MP4 and MOV outputs) needs 4.10.5 and moves to P04. Do not release without P04: MP4 and MOV outputs now export but drift. Outside the design, as issues: #106, #107, #108.
- **Issues:** #45; the exact-starts 4.3.5 functions.
- **Files:** `src/engine/remux_helper.py`:
  - `scan_join_packets`, `verify_join_packets`, `plan_clip_trim`, `trim_join_clip`;
  - in `run_join_job`, a new `stage_for_append`;
  - new `setup_coverage`, `add_inband_setup`, `verify_inband_setup`.

  Tests go in `tests/test_joining.py`.
- **Do:** exact-starts 4.10.1 to 4.10.4, and 4.3.5 detection, `add_inband_setup` and `verify_inband_setup`.
- **Accept:**
  - 4.10 tests 1 to 4, and test 5 for MKV;
  - every MKV join of the E14 fixtures is made by MKVToolNix (assert the log line), with sound placed within 2 ms.
- **Risk:** high (sound timing, packet rewriting).
- **Review:** yes, R2.
- **After:** P01 and its fixes, P02.
- **Ships alone:** for MKV output, yes. For MP4 and MOV, no: they would export with the drift of E14 f until P04.

**P04: 2a-ii, setup data at export, true sound durations and one edit per section**
- **State (1 December 2026):** built at `99d2a22` as the old 4.10.5, then found wrong in design (E16); the rework is P04b, which keeps what P04 built where exact-starts 4.10.5 says "as built". Not reviewed (R2). Earlier record: Built as designed: setup-data removal, true durations, one edit per section, the checks, level 3, notices H, I and J, and the log line for #107. Met: test 7, and tests 2 to 6 for whole H.264 + AAC clips, one trimmed section and HEVC without sound. Not met: HEVC with these sound clips and joins of several trimmed sections need a gap inside the sound track, which check 3 refuses because FFmpeg plays an extra packet there (#111); HEVC keyframes keep SEI copied from the setup data (#112). Further gaps: #113. Do not release: those joins now stop with notice I.
- **Issues:** #45, #92 F18 (for joins), #65 step 2 changes.
- **Files:** `src/engine/mp4_edits.py`; `src/engine/remux_helper.py` (the export stage in `run_join_job`, `remux(..., apple_hevc=True)` setup-data removal, section facts from `verify_join_packets`, notices H, I and J); `src/apple/MacRemuxHelperApp.swift`, only if the join check needs a field to show notice J; `tests/test_mp4_edits.py`, `tests/test_joining.py`.
- **Do:** exact-starts 4.10.5, except text and chapter re-timing. Joins with text tracks or chapters into MP4 or MOV take the level 3 decision of 4.4 until P05.
- **Accept:**
  - 4.10 tests 2 to 7 for joins without text tracks;
  - the Apple check finds every section in place, with sound within 2 samples, for MP4 and MOV, H.264 and HEVC, whole and trimmed;
  - the HEVC outputs hold the sources' own packets.
- **Risk:** high (index writing).
- **Review:** yes, R2.
- **After:** P03.
- **Ships alone:** together with P03, P04b and P05.

**P04b: sound at join points redesigned (exact-starts corrections 12 to 18, 4.10.2 to 4.10.5 as revised, E16)** (Sonnet at medium effort builds; Opus reviews in R2)
- **State (1 December 2026):** built in `10aa85c`, not reviewed (R2); decision D-054. Acceptance met: tests 1 to 4, 6, 7 and 9; test 5 within 1 ms everywhere and within 2 samples in Apple except whole HEVC with Apple AAC (3 samples) and MKV sources (up to 21 samples, the source's rounded times) (#122); test 8 except that whole AC-3 clips are **refused**, because the level 3 rule for sound other than AAC is wrong and was not replaced (#121), and the drift matches Apple within 0.83 ms, not 0.5, on trimmed H.264 (#122). Also open: #123. Issues (a) to (d) below are #115 to #118. #121 was then fixed (D-055): AC-3 is measured by packets and Apple's earlier reading, so whole AC-3 clips publish and trimmed ones that drift too far are refused; not reviewed.
- **Issues:** #111, #112, #113, #107, #108, #45, #92 F18 (for joins).
- **Files:** `src/engine/mp4_edits.py` (the planner, checks 3a and 3b, `plain_export_drift`); `src/engine/remux_helper.py` (`plan_clip_trim`, `plan_exact_start`, `sound_between` and `keep_priming_packet` callers with the new `quicktime` argument and packet counts; `trim_join_clip`; `verify_join_packets` and `section_facts` for `cut` and the last-packet allowance; `add_inband_setup` with `-copyts`; `stage_for_append` and `remux(..., remove_added_setup=…)` for the SEI rule and `sei_packet_count`; `line_up_join_sound` for which joins get edits, level 3 and the notices; `report_lost_cut_sound` and `unedited_drift` removed or narrowed); `src/apple/MacRemuxHelperApp.swift` only for notice J's new words if they live there; `tests/test_mp4_edits.py`, `tests/test_joining.py`, `tests/media_fixtures.py` (the Apple-AAC, MKV, short-sound and AC-3 variants); `docs/USER_GUIDE.md` (the "Sound at join points" paragraph).
- **Do:** exact-starts 4.10.2 (the last-packet allowance), 4.10.3 (packet counts and the end rule), 4.10.4 (`add_inband_setup` keeps times), 4.10.5 (all of it), and 4.4 level 3 as reworded. Keep what P04 built where 4.10.5 says so. Write a decision record (next free number) that supersedes D-053, applied from D-038 and the principles, not asked: AAC joins get aligned edits with a lap of at most one sound frame; no empty edit inside a sound track; other sound goes to level 3 on the measured drift; SEI copied from the setup data is removed when no source packet has its own. Add it to the decisions README and the #45 issue.
- **File these issues in the same sitting** (deferrals): (a) sound other than AAC at join points in MP4 and MOV (AC-3 trims drift 24 ms per join without edits and are refused; Apple reads AC-3 5.33 ms earlier than FFmpeg; E16 e, f); (b) filling a gap in a clip's sound longer than about a sound frame without an empty edit (E16 c); (c) when a join falls back to FFmpeg's joining path (MKVToolNix missing or refused), the MP4 export of AAC sound fails with "start offset changed", so nothing is published (#108's second half, seen again in E16 g before the allowance); (d) PCM joins into MOV stop at export when a clip's sound is shorter than its pictures ("PCM audio has a gap"), seen in E16.
- **Accept:** exact-starts 4.10.5 tests 1 to 9 pass, in particular: every AAC case of test 5 within 2 samples in Apple and 1 ms by time, with check 3b clean; HEVC outputs hold the sources' own packets (test 4); the short-sound fixture stops with notice I and AC-3 whole clips publish (test 8); Apple-AAC trims lose nothing in MP4, MOV and MKV (tests 5 and 7); whole MKV clips with AAC join with MKVToolNix and export to MP4 (test 5). All tests pass; `check_decisions_recorded.py` passes.
- **Risk:** high (sound timing, index writing, staging changes that also reach MKV joins).
- **Review:** yes, R2, on Opus. The review re-runs E16's cases on the built code.
- **After:** P04.
- **Ships alone:** together with P03, P04 and P05. Until P04b is built, do not release: `99d2a22` refuses HEVC 44.1 kHz and every multi-section trimmed MP4 or MOV join, and publishes Apple-AAC joins whose sound is 20 ms early in FFmpeg-based players.

**P05: re-timing text tracks and chapters in MP4 and MOV**
- **State (1 December 2026):** built in `897874c`, with #125 and #81 (brought forward from P38) fixed after it; not reviewed (R2). Built: 4.5.3, 4.5.4 check 5 and removal of the temporary rule. Acceptance met on generated H.264 + AAC clips (MKV sources) into MP4 and MOV, whole and trimmed, with subtitles and chapters: chapter times within 1 ms of the plan, planned chapter count, subtitle times equal to the plan, `chpl` rewritten, and AVFoundation reads the same chapters; trimmed HEVC + AAC with subtitles as before. Still stopping safely: a chapter running past the next one's start. MP4 and MOV clips with chapters are refused as inputs (#43).
- **Issues:** #45, #65.
- **Files:** `src/engine/mp4_edits.py`, tests.
- **Do:** exact-starts 4.5.3, and 4.5.4 check 5. Then remove P04's temporary rule for joins with text tracks or chapters (they go to level 3 until then). Text and chapter times follow the **video** edits; the sound laps of 4.10.5 do not move them.
- **Accept:**
  - joins with `tx3g` subtitles and chapters into MP4 and MOV;
  - chapter times within 1 ms of the plan, with the same number of chapters;
  - subtitle times equal to the plan;
  - the `chpl` box rewritten when present.
- **Risk:** moderate to high.
- **Review:** yes, R2.
- **After:** P04b.
- **Ships alone:** together with P03, P04 and P04b.

**P04c: the sound-led layout for MP4 and MOV joins, and the R2 fixes** (Sonnet at medium effort builds; Opus reviews in R2b)
- **State (1 December 2026):** built in four commits, not reviewed (R2b); decision D-060. Acceptance tests 1 to 7 pass on generated clips (test 7 with the test's own lead-in cut, since P08 has not wired lead-ins). Not built: check 5 and the lead-in keyframe retry. Differences: exact-starts 4.12, "As built". New issues: #135 to #140. The owner's check (#136): `build/owner-checks/h264-bframes-lead-ins.mp4` and `.mov` in the work worktree.
- **Issues:** #45 (R2 finding 1), #129 (MP3), #121 (AC-3 rule), #108, #92 F18 (for joins), #65 (the decode-delay rule that lead-ins need). File new issues in the same sitting for: (a) measuring ALAC, FLAC, Opus, Vorbis and TrueHD at join points in MP4 and MOV; (b) the QuickTime Player check of H.264 B-frame lead-ins (section 3), labelled as waiting on the owner; (c) per-section edits for sound other than AAC that runs longer than the pictures' layout (stops with notice I meanwhile).
- **Files:** `src/engine/mp4_edits.py` (new: `section_starts`, `decode_delay_tables`, the sound-led writer, checks 1 to 5; keep `apply_edits`, `new_index`, the text re-timing and the aligned planner); `src/engine/remux_helper.py` (`line_up_join_sound` calls the new layout for MP4 and MOV joins of two or more sections; `keep_plain_export`, `plain_join_measure` and the AC-3 drift rule go; `section_facts` gains samples per packet for every accepted codec; `remux`'s start-offset check skips sound tracks of such joins; `verify_join_packets` accepts lost skip and padding marks on sound tracks when the output is MP4 or MOV; `plan_clip_trim` keeps three packets before a cut for MP3 and applies the MP4/MOV end rule to every sound codec; notices H withdrawn, I reworded, J narrowed, K added; `stage_for_append` unchanged, every codec with a start skip); `src/engine/exact_starts.py` (notice K and the H.264 B-frame row, which `choose_start_method` applies only once P08 turns lead-ins on); `src/apple/MacRemuxHelperApp.swift` only if notice texts live there; `tests/test_mp4_edits.py`, `tests/test_joining.py`, `tests/media_fixtures.py` (MP3, E-AC-3, PCM-in-MOV and AAC + AC-3 variants); `docs/USER_GUIDE.md` ("Sound at join points" rewritten; the AC-3 rule and every claim that only Apple's players stay in step removed; MP3 in MP4 not played by Apple's players).
- **Do, in this order** (each step leaves the tests passing):
  1. **The decode-delay rule** (exact-starts 4.12, "Decode times"), with checks 2 and 3. On its own, against today's edits, this already fixes R2 finding 1 for AAC joins: rebuilding only the video decode times put R2's own files exactly on time in FFmpeg with AVFoundation unchanged (E17 b). Commit.
  2. **Section starts from the sound, one sound edit per track, merged video edits, the hold** (4.12 "Positions" to "Other tables"), with checks 1, 4 and 5, the multi-track rule and `HOLD_LIMIT`. Remove level 3's plain-export publishing and notice H. Commit.
  3. **Other codecs and #129:** samples per packet for MP3, MP2, AC-3, E-AC-3, DTS and PCM; three packets before an MP3 cut; the start-offset check limited to video; `verify_join_packets`' allowance; notice I for codecs not accepted. Commit.
  4. **Words:** notices I, J, K, the log line, the guide paragraph, and a decision record (next free number) that supersedes D-055: "MP4 and MOV joins hold the earlier picture instead of cutting sound; decode delay equal at every edit; AC-3, E-AC-3, PCM and MP3 accepted; H.264 B-frame lead-ins wait for a viewing check". Applied from D-038 and the principles, not asked (section 2 items 1, 2, 2a). Add it to the decisions README and to #45 and #129. Also make two test joins for the owner's check (section 3): H.264 with B-frames + AAC, lead-ins in sections 2 and 3, MP4 and MOV, saved in `build/owner-checks/` (git-ignored), and name them in HANDOFF.
- **Accept:** exact-starts 4.12 tests 1 to 7 (test 7 with P08); every case of test 2 within 2 samples in AVFoundation and 1 ms in FFmpeg by timestamps and as one run, with FFmpeg's picture starts at `T_k` within 1 ms; R2's cases re-run on the built code with FFmpeg sound compared against FFmpeg's own picture times (the comparison R2 found missing) all within 1 ms; whole AC-3, E-AC-3, PCM-in-MOV and MP3 joins saved; the short-sound fixture stops with notice I before export; all tests pass; `check_decisions_recorded.py` passes.
- **Risk:** high (index writing, sound timing, a changed user-visible behaviour: the hold).
- **Review:** yes, R2b on Opus: re-run E17's cases on the built code, in all three readings, and the R2 cases.
- **After:** P05 (built). It needs no other package.
- **Ships alone:** yes, and it should ship before any release: without step 1, MP4 and MOV joins published today are out of step in FFmpeg-based players.

**R2b result (1 December 2026):** it found that whole MP4 and MOV joins with AC-3, E-AC-3 or DTS sound ending a few milliseconds before the pictures were refused, which `origin/main` saved. Fixed under D-064 (#142), not reviewed.

**R2b: Opus review of P04c.** It re-runs E17 (exact-starts 9.11) and R2's measurements on the built code. When clean, close #45 and #129 if every case passes.

**R2: Opus review of P02 to P05, P04b included.** It includes re-running the E14 measurements on the built code. When it is clean, close #45 if every case passes, and comment on #92 and #73.

### Block C: exact starts in MP4 and MOV (exact-starts steps 1 and 3)

Under D-050, lead-ins come first here because they need no encoder and work for H.264. Block D then adds re-compression for MKV and, in P11b, for MP4 and MOV. From P11b on, Automatic prefers re-compression for HEVC in MP4 and MOV.

**P06: rest of step 1, and the corrected guard**
- **State (1 December 2026):** built, not reviewed (R3). Built: the join check's `starts` from window reads, the `reordered` forecast, `refuse_ffmpeg_join` and `ExactJoinFailed`, the untouched copy of the clips' descriptions, and the Run Log line saying how early a section starts. `exact_starts.BUILT` is empty, so every start between keyframes is reported as a keyframe start and no message offers another way. Differences: `clip` counts from 0; every frame number the check gives is an estimate and says "About frame"; there is one call of `refuse_ffmpeg_join`, because the join now has one FFmpeg append. The app does not show `starts` yet (P09).
- **Issues:** #65.
- **Files:** `src/engine/remux_helper.py`, `src/engine/exact_starts.py`, `tests/test_exact_starts.py`, `tests/test_joining.py`.
- **Do:**
  - join-check `starts` with window reads (exact-starts 2);
  - the `reordered` forecast and `refuse_ffmpeg_join` at both call sites, plus `ExactJoinFailed` (4.3.6, corrected);
  - `original_movies = copy.deepcopy(movies)` (4.4);
  - messages report the method actually used, which is still always the keyframe start.
- **Accept:** exact-starts 4.3.6 point 3 tests; the method table test; the join check reads only the window around each start (assert the command).
- **Risk:** moderate.
- **Review:** yes, R3.
- **After:** R2.
- **Ships alone:** yes.

**P07: `build_join` and fallback levels 1 and 2**
- **State (1 December 2026):** built, not reviewed (R3). Inactive: `exact_starts.BUILT` is empty, so `join_start_choices` decides nothing and reads nothing, and `trim_join_clip` refuses any method but the keyframe start. Acceptance met with the method set by the test: injected failures at append, verification and setup data each end in attempt 2 with notice E, a missed reorder never reaches FFmpeg's joining with a re-compressed start, a failed cut falls back on its own, `Cancelled` passes through, and attempts use new folders with the first removed. Differences: `build_join` takes two more arguments (the job's settings and the notices) and returns a dictionary, because later stages also need the track baseline, chapter identifiers and section facts. For P08 and P11b: level 2 acts only on re-compressed starts; a lead-in that fails its checks after export (4.12) is not retried yet (#138).
- **Issues:** #65.
- **Files:** `src/engine/remux_helper.py`, tests.
- **Do:** exact-starts 4.4, levels 1 and 2, with the staging and setup-data stage included (4.10.4).
- **Accept:** an injected failure at append, at verification and at setup data each end in attempt 2 with notice E; `Cancelled` is never caught; the attempt folders are new each time.
- **Risk:** high (restructures the join).
- **Review:** yes, R3.
- **After:** P06.
- **Ships alone:** yes. It is inactive until a section is re-compressed and tested by monkeypatching.

**P08: lead-ins switched on for MP4 and MOV**
- **State (1 December 2026):** built, not reviewed (R3), with check 5 and the keyframe retry (#138); decision D-065. Narrower than planned: only video without B-frames, because Apple's reader also stalled on HEVC lead-ins with B-frames (#147, waiting for the owner). Differences: exact-starts, "As built (P08)". Open: #147, #148, #149.
- **Changed after E17:** lead-ins use P04c's decode-delay rule and sound-led layout (exact-starts 4.5.2 point 8, 4.12). H.264 with B-frames gets a keyframe start with notice K unless chosen by hand, until the owner's QuickTime check (section 3). Acceptance adds exact-starts 4.12 test 7, and an AVFoundation decode of every lead-in output under a 60 s limit (a stall fails the check and falls back with notice E).
- **Issues:** #65, #42 (from the lead-in design only).
- **Files:** `src/engine/remux_helper.py`, `src/engine/mp4_edits.py`, tests.
- **Do:**
  - `plan_exact_start` for `'lead-in'` in the cutting loop;
  - `lead_in_frames` into the section facts of 4.10.5;
  - subtitles kept from `shown_from`, and chapters cut at `chapter_zero`;
  - 4.5.4 check 6, and level 3 notice E;
  - the completion message.
- **Accept:**
  - exact-starts section 5, test 2, including a rotated and mirrored copy;
  - an HEVC open-GOP B-frame lead-in (untested so far);
  - the Apple check shows exactly the chosen pictures, with sound within 2 samples.
- **Risk:** high.
- **Review:** yes, R3.
- **After:** P05, P07, P04c.
- **Ships alone:** with P09, which supplies the texts.

**P09: trim player, join check and guide for exact starts**
- **State (1 December 2026):** built, not reviewed (R3). The player's rules and the worker's are compared by a test, on the method table and on generated clips; the player was rendered offscreen and not clicked. The notes under the clip rows appear when a join compares the clips, and were not rendered. No per-section choice of method (P11c).
- **Issues:** #65, #66.
- **Files:** `src/apple/TrimPlayer.swift`, `src/apple/MacRemuxHelperApp.swift`, `docs/USER_GUIDE.md` (new topic "Starting a section on any frame", and "Sound at join points" under Joining), `tests/test_user_guide.py`.
- **Do:** exact-starts 4.6, and the notice texts of section 2.
- **Accept:**
  - the build passes and the guide tests pass;
  - a Swift fixture checks `startMethod` against the rows of `EXACT_START_CASES`;
  - the window is checked by an offscreen render only (not clicked).
- **Risk:** low.
- **Review:** yes, R3 (light).
- **After:** P08.
- **Ships alone:** with P08.

**R3: Opus review of P06 to P09.**

**P09b: files that hide pictures** ([design](history/hidden-pictures.md) section 2; release blocker, before P10)
- **State (1 December 2026):** built, not reviewed (review R3b); decisions D-067 and D-068. Differences: "As built (P09b)" in the design.
- **Review fixes (1 December 2026, `e23837e`, not reviewed):** sound and other tracks with several stretches (#160, D-070), open-GOP leading pictures (#162), and points 1 to 3 and 5 of #163; "As built (after review)" in the design.
- **Issues:** #151, #160, #162, #163.
- **Files:** `src/engine/mp4_edits.py` (`hidden_pictures`, `carry_edits`, `verify_carried`), `src/engine/remux_helper.py` (`remux`, `copy_plain`, `copy_spatial_movie`, `read_join_inputs`, the completion message), tests, `docs/USER_GUIDE.md`.
- **Do:** design section 2.
- **Accept:** design section 2.5.
- **Risk:** moderate.
- **Review:** yes, R3b (Opus), with R3's fixes.
- **After:** R3's fixes.
- **Ships alone:** yes.

### Block D: exact starts in MKV (exact-starts steps 5, 7 and 8)

**P10: assembling and checking a re-compressed section (functions only)**
- **State (1 December 2026):** built, not reviewed (R4). `src/engine/exact_sections.py`; differences in exact-starts, "As built (P10 and P11)".
- **Issues:** #65.
- **Files:** new `src/engine/exact_sections.py`, so that `remux_helper.py` does not grow; tests.
- **Do:** exact-starts 4.3.4 and 4.3.7, using the built `src/engine/lossless.py`. Not wired into joins.
- **Accept:** on the HEVC 8-bit and 10-bit fixtures (exact-starts section 5, test 3, first half), every picture is identical, the tail keyframe is placed correctly, and orientation is kept.
- **Risk:** high.
- **Review:** yes, R4.
- **After:** R3.
- **Ships alone:** yes (unused).

**P11: re-compression switched on for MKV**
- **State (1 December 2026):** built and on, not reviewed (R4); decision D-071. Tests in `tests/test_exact_sections.py`. #146 point 3 done. Not covered: section 5 test 5 (per-picture metadata, P12), real recordings, 4K, long runs, playback.
- **Issues:** #65.
- **Files:** `src/engine/remux_helper.py`, `src/engine/exact_sections.py`, tests.
- **Do:**
  - `'recompress'` in `build_join`;
  - the final-append timing measurement and correction (4.3.6 steps 1 to 5);
  - fallback levels 1 and 2 in use;
  - sources whose run carries SEI or RPU fall back with notice E until P12 (step 4 rule).
- **Accept:** exact-starts section 5, tests 3, 4, 6 and 7, and the stop test.
- **Risk:** high.
- **Review:** yes, R4.
- **After:** P10.
- **Ships alone:** yes.

**P11b: re-compression in MP4 and MOV, and the method chain** (exact-starts step 5b)
- **State (1 December 2026):** built and on, not reviewed (R4); decision D-072. Tests in `tests/test_recompression_mp4.py`; differences in exact-starts, "As built (P11b and P11c)". The bundled Apple helper already existed (`src/apple/apple_decode_check.swift`, built by `BuildApp.command`), so no build change; the new check compares against a stream copy of the source's own packets. Not covered: playback, 4K, long runs, HDR and per-picture data (P12), real recordings.
- **Issues:** #65, #72 (Apple decoding check); D-050.
- **Files:**
  - `src/engine/exact_starts.py`: the 4.11 rules, limits and the `method` override per section;
  - `src/engine/remux_helper.py`: the chain re-compression, then lead-in, then keyframe start in fallback levels 1 and 2; no setup-data removal when a run exists; completeness cleared;
  - `BuildApp.command` and a new `src/apple/apple_decode_check.swift`, the bundled helper made from P02's tool;
  - tests.
- **Do:** exact-starts 4.11, the "How re-compression is built" and "Run-time checks" parts, and its tests.
- **Accept:**
  - 4.11 tests, HEVC 8-bit and 10-bit, MP4 and MOV;
  - every picture identical in FFmpeg software, VideoToolbox forced and the bundled Apple check;
  - each fallback step taken under an injected failure;
  - (from [hidden-pictures](history/hidden-pictures.md), #151) an HEVC MP4 or MOV join with re-compressed starts hides no picture, can be joined again whole, and remuxes to MKV with every picture identical.
- **Risk:** high.
- **Review:** yes, R4.
- **After:** P11.
- **Ships alone:** with P11c.

**P11c: settings and per-section choice of method**
- **State (1 December 2026):** built, not reviewed (R4). Worker: `start_preference`, `exactStarts` and `trims[i].method`, notice S. Swift: `StartChoice`, the Start method menu, Settings → Joining; type-checked and compared with the worker by `test_trim_player.py`, not launched or clicked. The D-049 picture-shape settings are P32 and P33, not part of this package, and are not built.
- **Issues:** #65; D-050.
- **Files:** `src/apple/MacRemuxHelperApp.swift` (Settings → Joining, the two settings), `src/apple/TrimPlayer.swift` (the Start method menu and the per-method texts of 4.11), the job JSON (`trims[i].method`), `docs/USER_GUIDE.md` (the methods, player notes and settings), tests.
- **Do:** exact-starts 4.11, "The user can change the choice" and "What the trim player says".
- **Accept:**
  - the build passes;
  - Swift fixtures: a missing stored value means Automatic; the override reaches the job;
  - a worker test for each setting value and for an impossible override falling to the next method with notice E;
  - the guide tests pass.
- **Risk:** low to moderate.
- **Review:** yes, R4.
- **After:** P11b.
- **Ships alone:** with P11b.

**P12: per-picture metadata copy**
- **Issues:** #65, #74 (Dolby Vision stays switched off).
- **Files:** `src/engine/lossless.py`, `src/engine/exact_sections.py`, tests.
- **Do:** exact-starts 4.3.3 (step 7) and the refusal of enhancement layers. The fixtures follow 9.6.
- **Accept:** exact-starts section 5, test 5, checked independently with `dovi_tool` and `hdr10plus_tool`.
- **Risk:** moderate to high.
- **Review:** yes, R4.
- **After:** P11.
- **Ships alone:** yes.
- **State (1 December 2026):** built and on, not reviewed (R4); decision D-073. Tests in `tests/test_picture_metadata.py`; differences in exact-starts, "As built (P12)". Dolby Vision was switched on afterwards (D-077, #74: `DOLBY_COPY` true, notice F removed). Not covered: real HDR10+, Dolby Vision or HDR10 recordings, a real second video layer, playback.

**P13: space, progress, stop, records** (Haiku or Sonnet)
- **Issues:** #65, #45.
- **Files:** `src/engine/remux_helper.py`, `docs/decisions/` (a new record "Exact-start method for each output", applied from D-038 and D-040; a new record "Sound at join points", applied from D-038 and D-044 with the items of section 2 points 1 to 3), `docs/decisions/README.md`, `docs/PROJECT_PLAN.md`.
- **Do:** exact-starts 4.7 (with the 2a additions), 4.8 and 4.9.
- **Accept:** a space test, a stop test, the decision-register check, and a comment on #65.
- **Risk:** low.
- **Review:** light, in R4.
- **After:** P12.
- **Ships alone:** yes.

- **State (1 December 2026):** built, not reviewed (R4). Space and Stop were already in place; added a space test, reasons for a method not used, a note on long runs, and decisions D-074 and D-075. Details: exact-starts, "As built (P13)".

**R4: Opus review of P10 to P13, including P11b and P11c.** #65 stays open after it for the owner's manual acceptance (exact-starts step 9).

**Later (after the release unless the owner asks otherwise): files that hide pictures** ([design](history/hidden-pictures.md) section 3). Each needs an Opus review.

- **P13a: MKV and conversions for sources that hide pictures** (#156). HEVC only for MKV; H.264 stays refused. After P11.
- **P13b: joins of files trimmed elsewhere (one stretch)** (#155). Times count from the first shown picture, in the worker and the trim player. After P11c.
- **P13c: joins of files with several stretches, the app's own included** (#154, #158). Large and risky. After P13b.

### Block E: other known faults

**Triage of the open fault issues (2 December 2026, built, not reviewed):** every open fault issue in the list was checked against the branch; the table of outcomes is in [triage-fixes.md](history/triage-fixes.md). Seven fixes were made (#118, #127, #139 wording, #164 audio export, #165 PCM layout, #175 two cases) and the review of #183 was fixed (S1 to S4 and minors).

**DS1: Opus diagnosis sessions** (read-only; they may run alongside Block B or C). The answers are written into this file as short designs, committed between packages.
- **(a) #48:** carrying or converting `mov_text` in joins. Decide whether it is carried or converted, and what styling survives each way (D-044).
- **(b) #72 item 1:** a trimmed open-GOP HEVC section shows one picture early in FFmpeg-based players.
- **(c) #74 items 3 and 4:** Dolby Vision joins into MOV, and RPU clips failing the joined-MKV check; MV-HEVC spatial and spherical joins into MOV or MP4.

**P14: TrueHD cuts**
- **Issues:** #42.
- **Files:** `src/engine/remux_helper.py` (`plan_clip_trim`, `sound_between`), tests.
- **Do:** section 2 point 4 of this plan. Check first that FFprobe marks TrueHD major sync packets as keyframes; if not, read the major sync signature (`0xF8726FBA`) from the packet data. Test fixtures come from `ffmpeg -c:a truehd -strict -2`.
- **Accept:** trimmed TrueHD sections join into MKV, and the sound is placed by timestamps within 1 ms.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5). FFprobe marks TrueHD major sync packets as keyframes, so no signature read was needed. Reproduced first: a cut at 1.001 s failed with "Preparing the clip changed the packets in track 2". Now `from_major_sync` starts the sound at the first marked packet. Tests: `tests/test_truehd_cuts.py`.

**P15: MP4 and MOV chapters in Joining**
- **Issues:** #43.
- **Files:** `src/engine/remux_helper.py` (`read_join_inputs`, the 4.10.4 staging with `-map_chapters 0`), tests.
- **Do:** treat the QuickTime chapter text track as chapters, not as a track to pair, and carry them by the existing chapter logic.
- **Accept:** MP4 and MOV clips with chapters join into MKV, MP4 and MOV with their chapters.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5). Reproduced first: both clip types were refused with "needs a video track and can only contain video, audio and subtitle tracks". The fix is in `join_probe`, not `read_join_inputs`, so every later probe of the clip agrees. Tests: `tests/test_quicktime_chapters.py`.

**P16: `mov_text` in joins**
- **Issues:** #48.
- **Files:** `src/engine/remux_helper.py`, tests.
- **Do:** the design from DS1 (a).
- **Accept:** the design's tests.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** DS1 (a), P05.
- **Ships alone:** yes.
- **Design (DS1 a, written 1 December 2026 by the builder after measuring; applies D-044 and D-032):**
  - **Measured (FFmpeg, generated clips):** MKV cannot hold `mov_text` as it is (the old failure: "Subtitle codec mov_text is not supported"). Converted to SubRip text it keeps the words, line breaks, bold, italic and underline, and a font size comes out as a `font size` tag. Colours, fonts, boxes, positions, highlights, karaoke and links that a `tx3g` track can hold were not seen to survive; a colour was not present in the FFmpeg-made source, so colour was not measured.
  - **Choice:** convert, not carry unchanged. Carrying `tx3g` samples natively would need a new container-level join path, and MKVToolNix, which does the joining, cannot hold them. The clip is staged to MKV with the text converted (`-c:s srt`), which MP4 and MOV outputs turn back into `mov_text` as they already do for MKV sources; `join_track_signature` treats the two as the same kind, so they pair.
  - **Styling (D-044, D-032):** what is lost is named in the join check as a notice that needs approval, as recording details do (`acceptDetailLoss`, `TEXT_STYLING`). Nothing is lost silently. Decision: D-079.
  - **Cuts:** the text track of a cut section is written as a SubRip file at the section's own times (FFmpeg's own conversion moved cues by the length of sound kept from before the cut). MP4's empty gap samples are not cues, so a cut no longer refuses them as "on screen". A re-compressed exact start is not used for such clips yet (it falls to a hidden lead-in or the keyframe start, with the reason).
  - **Checks:** the staged text is read back and compared cue by cue (words and times, within 2 ms) before joining.
- **State (1 December 2026):** built, not reviewed (R5). Tests: `tests/test_text_subtitles_join.py` (MP4 and MOV clips with `mov_text`, whole and trimmed, into MKV, MP4 and MOV; the notice; the approval).

**P17: write lost details back** (metadata E.1 step 4)
- **Issues:** #89 F15, #49, #92 F18 (plain MKV-to-MP4 remux), #88 F14, and #59's note that M4A from video loses file metadata.
- **Files:** `src/engine/remux_helper.py`, `src/engine/library_metadata.py` (the `elng` box writer), `src/engine/audio_export.py`, tests.
- **Do:** metadata-and-formats B.8 rows for regional languages, AAC start padding and M4A tags. F18 reuses P04's code for true durations and the AAC edit (as reworked in P04b: the first edit is placed to the sample, which FFmpeg also honours).
- **Accept:** `mkvmerge -J` shows `language_ietf`; `elng` is present with packet hashes unchanged; decoded audio is identical to the original (hash and sample count as B.8); the M4A tags read back.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** P04b.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5), D-080. Reproduced then fixed: #89 (an MKV en-GB track lost it in a remux to MP4 or MOV, and back from MP4 or MOV to MKV); #92 (AAC start skip 1008, decoded 16 samples off; now the source's 1024 with its own sample lengths, decoded hash equal to the original); #88 (M4A from an MKV was refused for `date_recorded`, `original_media_type` and the original flag; now written and read back). #49 was already fixed for joins: a test now shows en-GB kept in MKV, MP4 and MOV joins. The M4A-from-video file-metadata note of #59 is covered for non-QuickTime sources only. Tests: `tests/test_write_back_details.py`.

**P18: APAC copy details**
- **Issues:** #59, #62.
- **Files:** `src/apple/AppleAudioCopy.swift`, `src/engine/remux_helper.py`, tests.
- **Do:** verify that the Apple copy keeps languages and chapters, write them back where it does not (D-046), and report what cannot be written (D-032).
- **Accept:** generated APAC file (AVAssetWriter, as in #59): language and chapters read back after an M4A, MOV and MP4 copy.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5), D-081. Measured with a generated first-order ambisonic APAC file (AVAssetWriter, `tests/apac_fixture.swift`) with language eng, en-GB and two chapters: Apple's copy kept the language and en-GB in every copy to M4A, MOV and MP4, and kept the chapters in a copy of every track, but left the chapter text track out of the sound-only copy (the M4A export). `AppleAudioCopy` now carries it. `apple_copy_losses` reads languages and chapters back after each copy and names what is missing (D-032). Not tested: real iPhone APAC, several audio tracks, player behaviour. Tests: `tests/test_apple_copy_details.py`.

**P19: lesser findings, Python** (#72 items 2 to 6, #74 items 1 and 2)
- **Issues:** #72, #74.
- **Files:** `src/engine/remux_helper.py`, `src/engine/recording_details.py`, `src/engine/library_metadata.py`, tests.
- **Do:**
  - put the Dolby Vision configuration into `join_track_signature`;
  - stop an iTunes-style user-data list with a blank name from blocking the MP4 remux;
  - drop or recompute camera details that a trim makes untrue, and show names instead of four-letter codes;
  - have one function, not two, clear the HEVC completeness mark;
  - refuse to join clips whose placement offsets differ (D-043 rules out two settings under one);
  - leave out `major_brand`, `minor_version` and `compatible_brands` when putting source keys back.
- **Accept:** one test for each item.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5). Tests: `tests/test_lesser_findings.py`; each fails on the parent commit.
  - Dolby Vision is now part of `join_track_signature` (D-078 already refused mixed clips at the door; this makes pairing agree).
  - One function clears the HEVC completeness mark: `video_preservation.hevc_configuration_without_completeness`; the join's name for it points at it.
  - Joins refuse clips turned alike but placed differently (`refuse_mixed_placement`, `video_placement`; D-043). Not put into the signature, because the output's own matrix keeps no offsets and its check would then fail.
  - Keys that name the file's brand are not put back from a source's own key box (`FILE_BRAND_KEYS`); reproduced on a generated file, as the issue said.
  - Names instead of four-letter codes for known entries (`detail_name`, more `NAMES`); unknown codes keep their code.
  - Blank-named iTunes-style entries: could NOT reproduce a block of the MP4 remux (all three generated shapes remuxed to MP4 and MOV with nothing lost). What did fail: an MKV copy crashed on an entry whose kind is four zero bytes, and a blank name was shown as an empty “” . Now named "(no name)", never passed to FFmpeg.
  - Camera details after a trim: nothing is dropped or changed (keep-both principle); the log says the kept date or place tells when the whole clip began, not the chosen start (`trimmed_detail_note`). Whether to recompute them instead is a question for the owner.
  - #72 item 3 (Apple decoding of joined HEVC) is P11b's work (`check_apple_runs`), not repeated here.

**P20: open-GOP lead-in picture, and Dolby Vision joins**
- **Issues:** #72 item 1, #74 item 4, then the Dolby Vision row of exact-starts section 2.
- **Files:** as DS1 (b) and (c) say.
- **Do:** the DS1 designs. Notice F is already removed (D-077); the Dolby Vision fixture ran end to end on generated clips.
- **Accept:** the designs' tests and exact-starts section 5, test 5, with Dolby Vision switched on.
- **Risk:** high.
- **Review:** yes, R5.
- **After:** DS1 (b) and (c), P12.
- **Ships alone:** yes.
- **State (1 December 2026):** diagnosed; NOT built. The owner question was answered from principles (D-084, section 3): nothing changes; the optional setting is #174. Dolby Vision half done by D-077 and D-078.
- **Design (DS1 b, written 1 December 2026 by the builder after measuring):**
  - **Measured (FFmpeg 9.0.2, generated 320x180 HEVC, open group, 3 B-frames, a keyframe each second):** clip A (100 pictures) then clip B from its keyframe at picture 51, start method "keyframe", MKV and MP4. All 150 pictures are there and unchanged, but B's keyframe is shown after A's picture 98 and before 99, two places early. Cause: B's keyframe is a clean random access picture (CRA) with no end-of-sequence unit before it, so a decoder numbers it by the pictures before it in the file (its order number is lower than A's last two), and shows it first.
  - **The cure named earlier does not work here.** An end-of-sequence unit before the keyframe (what D-071 does for re-compressed starts) was inserted into the joined stream and decoded: FFmpeg then shows the keyframe in the right place, but A's last two pictures (still waiting to be shown) are thrown away, 148 pictures instead of 150. This is what the H.265 standard asks of a decoder (pictures not yet shown are dropped at such a keyframe). It is harmless in D-071 only because those runs have no reordering at their end.
  - **What would work without losing a picture:** start such a section by re-compression (D-072's first method), not at its keyframe, even when the asked start is a keyframe; the run starts a new sequence, and the A tail is complete before it. Cost: encoding time and different packets for the first second of that section; the pictures are identical.
  - **Not built (answered from principles, D-084):** this was a trade between a one-picture glitch in FFmpeg-based players (Apple's players show the right order) and re-compressing a second of video for every such join. Decided: no by default, offered later as a setting off by default (#174). Nothing in `src` changes for it.
  - **Dolby Vision half of P20 (DS1 c, #74 item 4):** already done by D-077 and D-078: not reproducible with generated profile 8.1 and 5 clips; mixed clips are refused. No further change.

**P21: MV-HEVC spatial and spherical joins into MOV and MP4**
- **Issues:** #74 item 3, #60.
- **Files:** as DS1 (c) says.
- **Do:** the DS1 (c) design. If the design says it needs real recordings, build only what the generated fixtures can prove and say so on #60.
- **Accept:** the design's tests.
- **Risk:** high.
- **Review:** yes, R5.
- **After:** DS1 (c), R2.
- **Ships alone:** yes.
- **State (1 December 2026):** built in part, not reviewed (R5), D-082: the two-view refusal; the rest measured and designed below, not built.
- **Design (DS1 c, written 1 December 2026 by the builder after measuring):**
  - **Measured (generated Matroska clips made with MKVToolNix, joined by the worker; `tests/test_spatial_joins.py`):** side-by-side stereo is kept in an MKV join and in an MP4 join (the layout box is written and read back), and a MOV join is refused ("lost its MP4 stereo layout box"). A spherical (equirectangular, yaw 20) join is kept in MKV and refused in MP4 and MOV with "Use MKV to retain them". So nothing is lost silently for these; the refusals come after the whole intermediate join has run (slow, safe).
  - **Found and fixed:** a join of clips with two views in one track (Apple spatial video, MV-HEVC) went through FFmpeg, which copies the first view only. Joins now refuse such a clip at the start, saying so (`has_second_view`; Dolby Vision's `dvh1` and `dva1` sample names are not a second view). Tested with described clips only.
  - **Not built, needs real recordings:** a native MP4 and MOV join that appends the sample tables of clips with identical sample entries (`hvc1` with `lhvC`, `vexu`, `hfov`, `st3d`, `sv3d`, as Apple writes them). `mp4_edits.py` already writes edit lists and rewrites the index, so the writer exists in part. It cannot be proven here: no MV-HEVC or spherical MP4 can be generated, and the one iPhone recording tested in #60 is not available to this run. Said on #60.

**P22: trim player and saving**
- **Issues:** #64, #68.
- **Files:** `src/apple/TrimPlayer.swift`, `src/apple/MacRemuxHelperApp.swift`, `src/engine/library_metadata.py` (`publish_file`), tests.
- **Do:**
  - end the file scan's process when the player closes;
  - keep keyboard shortcuts working after typing a time (move focus back on submit);
  - read free space on a timer or when the folder changes, not on every redraw;
  - with packets that have no duration, use the frame duration so that the player and the join agree;
  - on drives without hard links, rename the file in without replacing where the drive allows it, so that a kill leaves no empty file under the real name. On exFAT and FAT32 that is not possible: the placeholder-then-replace last resort stays (D-086). A hidden reservation file beside the target was the other design; it is only an option, noted in #175.
- **Accept:** the build passes; Swift fixtures for the scan ending and the shortcut focus; a Python test simulating a kill between reserving the name and moving the file in.
- **Risk:** low to moderate.
- **Review:** yes, R5.
- **After:** P09.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5). Scan ending was already done (d3a7752, #114). Free space: `FreeSpaceLabel`, read off the window, every 30 s. Focus: Return in a text field gives focus back (`handle` in `TrimPlayer.swift`). Durations: `fill_missing_durations` uses the middle step, as the player does. Saving: `_rename_without_replacing` (macOS RENAME_EXCL) before the old claim-then-replace, which stays as a last resort. On exFAT and FAT32 neither hard links nor RENAME_EXCL work (ENOTSUP), so there saving still uses the placeholder-then-replace last resort, and a force-quit or power cut between the two steps can leave an empty file under the name (Stop cannot); an existing file is never replaced (D-086, corrected after the review, #175). `./BuildApp.command` succeeded; the player was not run, so the focus change and the label are not shown to work; no Swift fixtures were written (the project has none for these views). Tests: `tests/test_publish_file.py`.

**P23: regression tests and colour range** (Haiku or Sonnet)
- **Issues:** #17, #32, #36, #46.
- **Files:** `src/engine/remux_helper.py` (`verify_metadata`, colour range), tests.
- **Do:**
  - add media regression tests for #32 (priming and chapters), #36 (long clip first) and #46 (commentary to MOV);
  - for #17, treat an unspecified colour range as equal to the MP4 muxer's default.
- **Accept:** the #17 fixture from the issue remuxes to MP4; the three regression tests fail on the parent of each fix and pass now.
- **Risk:** low.
- **Review:** light, in R5.
- **After:** R2.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R5), D-083. Tests: `tests/test_regressions_p23.py`, run against 2eef008 (where the issues were found): #17 (remux and join), #32 and #46 fail there and pass now. #36 did not fail at 2eef008 with a generated pair (12 s then 3 s, sound converted), so it guards only. #17: an unspecified range equals limited in MP4 and MOV; full range stays a change.

**R5: Opus review of P14 to P23**, in two sittings if large.

### Block F: the metadata and format plan (metadata-and-formats E.1 steps 1 and 4 to 14)

**P24: inventory check for remux and plain copy**
- **Issues:** #96 F22, #70, #3.
- **Files:** new `src/engine/inventory.py`, `src/engine/plain_copy.py`, `src/engine/remux_helper.py`, tests.
- **Do:** E.1 step 1 for plain copy and remux; the SEI-only and parameter-set-only digests (B.8 last row). Unexplained differences become D-032 notices.
- **Accept:** each known loss in B.2 and B.3 is reported, not passed.
- **Risk:** high (central check).
- **Review:** yes, R6.
- **After:** R5.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R6). `src/engine/inventory.py` lists what a track holds that the older checks did not compare: field order (by family, top first or bottom first, because FFmpeg reads Matroska's top-first as `tb` and the same video in MP4 as `tt`), chroma location, the sound's start delay (within 1 ms; not for MP3, whose 1105 is the decoder's own constant), closed captions and film grain flags, programmes (more than one), a track's language and title, file tags and chapters (plain copy), and the SEI messages and parameter sets of H.264 and HEVC (F22). Anything lost is named and goes through `agree_to_losses` (D-032). Reproduced on the parent first: a container-only chroma location (top left) was lost in MP4 and MOV without notice; two programmes were mixed into one file without notice; a plain copy that dropped the SEI messages was passed. Not reproduced: the `fiel` box of interlaced H.264 in MOV (FFprobe reads the field order from the stream, so the field order is kept). Tests: `tests/test_inventory.py`. Fix after review (#177 point 2): software and downloader tags (ISFT, encoder, purl) are no longer losses; `predicted_inventory_loss` offers the likely losses (programmes, titles, regional languages, chroma position) with a class phrase through the existing "Continue Without Them" dialog and `accept_metadata_loss`, and the class approves only named track and file details, never the video's SEI messages or parameter sets; `join_inventory_check` names a changed video track count. Tests: `tests/test_inventory_177.py`.

**P25: inventory check for joins and audio outputs**
- **Issues:** #70.
- **Files:** `src/engine/inventory.py`, `src/engine/remux_helper.py`, `src/engine/audio_export.py`, tests.
- **Do:** E.1 step 1 for the remaining paths.
- **Accept:** B.4 and B.5 losses are reported.
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P24.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R6). Joins compare the first clip's video with the output (chroma location, field order, parameter sets) and name what is missing; `acceptDetailLoss` approves such notices as a class, because the join check cannot name them before the join is made (follow-up #176). The join's own sound is not compared with the first clip's: trimmed joins legitimately change its start delay (1024 became 1136 to 2176 samples), and `check_join_sound` checks it. Audio outputs (M4A, MP3, OGG) go through the same check. Not tested: Vorbis (this FFmpeg has no Vorbis encoder), Opus to OGG with a pre-skip other than FFmpeg's own, SEI messages of joins (a cut can remove them with their pictures). Tests: `tests/test_inventory.py`.

**P26: timecode**
- **Issues:** #77 F3.
- **Do:** E.1 step 5.
- **Accept:** `rich.mov` to all three outputs and back (the fixture recipe is in the research folder named by metadata-and-formats; regenerate it if that folder is gone).
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P25.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R6). Reproduced first: a MOV with a time code track failed to MKV (FFmpeg status), MP4 (no tag for the track) and MOV (`KeyError`). The track is no longer copied as a track when the video states the same time code as its TIMECODE tag; MKV keeps the tag, and MP4 and MOV get the track again from FFmpeg's muxer. Measured: MOV to MKV, MP4 and MOV and every pair back keeps `01:02:03:04`; a video that states a time code with no track also gets one in MP4 and MOV. Not tested: that an editing program reads the written track, drop-frame time codes, several time code tracks. Tests: `tests/test_timecode.py`. Fix after review (#177 point 3): the time code track is dropped only when its tags are time code, language, handler name and reel name; the reel name goes back as MOV's own (muxer) or as the video's REEL_NAME tag in MKV, and in MP4, which has no place for it, it is named as a loss with any other tag (`timecode_losses`, also offered at inspection).

**P27: HDR10 metadata from the stream, and staging precision**
- **Issues:** #83 F9, #82 F8.
- **Do:** E.1 step 6.
- **Accept:** as E.1 step 6.
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P25.
- **Ships alone:** yes.
- **State (1 December 2026):** built, not reviewed (R6). F8: the staging check now compares mastering values in steps of 1/50000 on both sides; reproduced on the parent (an HDR conversion of an MKV with mastering metadata failed with "changed video side data"), completes now. F9: for HEVC whose container states no mastering display or content light level but whose first picture does, remux writes them as the container's own: MKV through `mkvpropedit`, MP4 and MOV as `mdcv` and `clli` boxes (`hdr_metadata.set_mp4_hdr_boxes`). Video packets are unchanged. Not done: joins to MKV (made by MKVToolNix, not remux); not tested: Apple's players with the written boxes, HDR10 in H.264, values that change during the clip. Tests: `tests/test_hdr_p27.py`. Fix after review (#177 point 1): a content light level of 0 and 0 ("unknown") is not written or predicted, and without `mkvpropedit` the write is skipped with a log line instead of failing after the copy.

**P28: TS and PS plain copy, part 1**
- **Issues:** #71.
- **Do:** E.1 step 7, first half:
  - a warning allow-list instead of `-xerror` for the TS family;
  - damaged packet times reported;
  - PS sound timestamp repair, with the predicted-timeline check of C.2.
- **Accept:** `damaged.ts`; `prog.mpg`, `.vob` and `.evo` to MP4 and MOV.
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P25.
- **Ships alone:** yes.
- **State (2 December 2026):** built, not reviewed (R6). Reproduced on the parent first: a transport stream with a few packets removed and two damaged stopped with "corrupt input packet" (FFmpeg `-xerror`), and a program stream whose sound frames share a time stopped MP4 and MOV with "Non-monotonic DTS" (MKV copied it with the wrong time kept). Now: for a transport stream FFmpeg runs without `-xerror` at `-v level+warning`; its "Packet corrupt" and "corrupt input packet" messages are the allow-list (their times are reported, 1.40 s and 1.80 s in the fixture), any other error or fatal message or a non-zero status still stops the copy, and other warnings are ignored as before (they were invisible at `-v error`). For a program stream, AC-3, E-AC-3, MP2 and DTS tracks are checked for frames that share a time (`plain_copy.timing_repair`); only when each changed frame then lies on the frame grid between its neighbours (within one tick) is FFmpeg's `setts` applied, and the written times are compared with the prediction (1.5 ms). Otherwise times are copied as they are and the log says so. `.evo` is accepted by the worker (P36 adds the other extensions and the Swift file filters). Measured: damaged.ts to MKV, MP4 and MOV with equal packet counts and equal data hashes; prog.mpg, prog.vob and clip.evo to all three with every sound step 32 ms (MKV 31 to 33 ms). Not tested: real broadcast or disc recordings; the fixtures are made by `tests/broadcast_fixtures.py`, and the program stream fault is imitated by hand (FFmpeg's own writer never produced it here), so real VOBs may show other patterns, which are then left as they are; MPEG-1 system streams (prog.mpg from FFmpeg's `-f mpeg`) copy without the fault; damaged files with other FFmpeg messages (those stop the copy). Tests: `tests/test_ts_ps_copy.py`.

**P29: TS and PS plain copy, part 2**
- **Issues:** #71.
- **Do:** E.1 step 7, second half: reformat Blu-ray and DVD LPCM with a decoded-sample check; send TS and M2TS files with PGS through the full workflow.
- **Accept:** `disc.m2ts` to all three outputs, with decoded samples identical.
- **Risk:** moderate.
- **Review:** yes, R6.
- **After:** P28.
- **Ships alone:** yes.
- **State (2 December 2026):** built, not reviewed (R6). Disc PCM (`pcm_bluray`, `pcm_dvd`) is written as `pcm_s16le` (16-bit sources) or `pcm_s24le` (20 and 24 bits) into MKV, MP4 and MOV, and checked by comparing the SHA-256 of both sides decoded to 32-bit PCM (`remux_helper.decoded_digest`); a tampered decode is refused (test). WebM still refuses it. The log says the track was reformatted. A transport stream with a PGS track (`plain_copy.needs_full_workflow`) is offered the full options by `queue_inspection`; `run_native_job` first copies it to a staged MKV named after the source (`copy_plain`, verified), then runs the whole workflow from that file, removes the staging folder at the end, and sends only the original to the Trash when that is asked. Measured on generated files: `disc.m2ts` (H.264, 5.1 24-bit PCM, 5.1 AC-3), a 16-bit variant and a DVD PCM `.vob` to all three outputs with identical decoded samples; the AC-3 track stays byte for byte; AVFoundation decodes the PCM in the MP4 and MOV (about 4 s of samples); a PGS M2TS to MKV keeps the PGS track, and to MP4 and MOV writes the `.subtitles` folder with `.sup` files. Not tested: real Blu-ray or DVD PCM (20-bit, 7.1, other rates), channel order of PCM in MKV (FFmpeg writes no layout, so a player may assume 5.1 back instead of side), players other than AVFoundation, PGS from a real disc, OCR on the TS route, DVB bitmap subtitles (not routed), a real `.m2ts` of several hours (the staged MKV needs the free space of a second copy). Tests: `tests/test_ts_ps_copy.py`.

**R6: Opus review of P24 to P29.**

**P30: TS splices and programme-table changes**
- **Issues:** #94 F20, #71.
- **Do:** E.1 step 8 and C.1. Joining the parts uses Block B's join, so it gets the 4.10 fixes.
- **Accept:** `splice.ts`, `hsplice.ts`, `pmtchange.ts`: every packet present once, sync within each part, durations that add up.
- **Risk:** high.
- **Review:** yes, R7.
- **After:** R6.
- **Ships alone:** yes.
- **State (2 December 2026, later):** the picture-shape part is built (not reviewed, R7): recordings with the same tracks but different picture shapes (`shape.ts`, and H.264 4:3 then 16:9) are put end to end with FFmpeg's concat copy, the packet count of every track is checked against the parts, and the result goes through the ordinary copy, which keeps each shape in MP4 and MOV and declares one in MKV (P32). Sound stays in step within each part (checked); every packet is present once (MPEG-2: byte-equal hashes in all three outputs); durations add up. Parts with FEWER OR DIFFERENT TRACKS (`pmtchange.ts` as the review fixture makes it) are still refused before anything is saved: the track pairing needs an owner decision, filed as #179. The real `pmtchange.ts` (a programme table change with the same tracks) already worked. Not tested: real recordings; the concat route for parts whose sound lengths differ much from their picture lengths.
- **Earlier state (2 December 2026):** PARTLY built, not reviewed (R7). `src/engine/ts_segments.py` finds recordings joined end to end (continuity counters break and the sound's timestamps then jump back or over 2 s ahead; damage has no jump and is not cut) and programme table changes (the set of programme map PIDs, or a programme's tracks, changes), cuts at the exact packet (M2TS prefix included), and `copy_spliced` copies each part to a staged MKV, then joins them with `run_join_job`. Measured on generated files: cut at the exact packet, parts byte-equal to the original recordings; same-shape splices and PID-change splices join to MKV, MP4 and MOV with every packet present once and durations adding up. NOT done: splice.ts and hsplice.ts as the plan generates them (4:3 then 16:9) and pmtchange.ts with fewer tracks are refused before anything is saved, naming the difference, because the join refuses different shapes and tracks (needs P32 and the pairing layout). Not tested: real recordings; files of many GB (the scan reads the whole file in Python).

**P31: several programmes**
- **Issues:** #93 F19.
- **Files:** worker and a chooser in the Remuxing options sheet (Swift).
- **Do:** E.1 step 9: one output per programme by default, and the user may pick.
- **Accept:** `multi.ts`.
- **Risk:** moderate.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** yes.
- **State (2 December 2026):** worker and chooser built, not reviewed (R7). The chooser: the worker's inspection lists the channels (`inspection_programmes`); the per-file options sheet shows a Channels list of tick boxes (the last one stays ticked); the job carries `programmes`, left out when every channel is chosen. Type-checked with the BuildApp.command flags and compared with the worker by a source test; not launched or clicked. `programme_list` reads `ffprobe -show_programs`; `copy_plain` of a transport stream with more than one programme copies each chosen one (job key `programmes`, a list of programme numbers; default all) through the ordinary plain copy limited to that programme's tracks and carrying its own `service_name` and `service_provider` tags; the first goes to the destination, the others to `name - channel name`; taken names stop everything before anything is written. This replaces the mixed copy and its "programmes mixed into one file" notice for such files. Measured on a generated two-programme file (One: video and sound; Two: video and two sounds) to MKV, MP4 and MOV. Not tested: real broadcast multiplexes (many programmes, shared PIDs, programmes whose tracks overlap), channel names with characters that a file name cannot hold beyond `/`, `:` and backslash, multi-programme files that also hold splices (not cut). Tests: `tests/test_ts_ps_copy.py` (`ProgrammeTests`).

**P32: picture-shape changes, worker**
- **Issues:** #95 F21, #70, #23; D-049.
- **Do:**
  1. **First**, the Apple check of C.3. Read each sample's format description with AVFoundation for:
     - H.264 and HEVC MP4 without `pasp`;
     - MPEG-2 with one sample entry per shape.

     If Apple does not follow the change, stop and report: MP4 and MOV would then need an owner decision.
  2. Then E.1 step 10:
     - detect the shapes and their times;
     - for MP4 and MOV, write no `pasp`, or one entry per shape;
     - for MKV, declare the shape that D-049 chooses, using a new worker option `pictureShape`, set to `longest`, `first` or `choose:<n>`;
     - give a D-032 notice naming the times shown in the other shape.
- **Accept:** `continuous.ts` and `splice.ts` to all three outputs; the AVFoundation format descriptions change at the switch.
- **Risk:** high.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** with P33 for the settings.
- **State (2 December 2026):** worker built for a recording that changes shape inside one stream (`continuous.ts`), not reviewed (R7). Apple check done first: with one sample description per shape, AVFoundation follows the change for MPEG-2, H.264 and HEVC in MP4 and MOV (description and decoded pixel shape change at the switch, every picture decodes); with no `pasp` or a change in the video data alone it does not follow MPEG-2 and stops decoding H.264 and HEVC at the change (error -12137). So the plan's "no `pasp`" for H.264 and HEVC is replaced by one description per shape for all three codecs (D-087). `src/engine/picture_shapes.py` reads the shapes from key pictures of the source (`-skip_frame nokey`), lifts each new shape's setup data from the source, and rewrites the sample tables of the written MP4 or MOV (pictures untouched; read back and compared); `keep_picture_shapes` in `copy_plain`. MKV: `mkvpropedit` sets the display size to the shape chosen by the job key `pictureShape` (`longest` default, `first`, `choose:N`) and the log names where the other shape is shown. A change that MP4 or MOV cannot keep stops the job with nothing saved. Measured on generated MPEG-2, H.264 and HEVC files that go 4:3, 16:9, 4:3 (`tests/test_picture_shapes.py`, Apple's reader through `tools/shapecheck.swift`). Not tested: real broadcast recordings; open-group streams where leading pictures of the old shape follow the new key picture; shape changes in program streams; files of many GB (the source is read once for key pictures and once per new shape for a few seconds); sound with a different start. A recording that holds several recordings end to end with different shapes is the P30 remainder.

**P33: picture-shape setting and chooser (D-049)**
- **Issues:** #70, #71; D-049.
- **Files:** `src/apple/MacRemuxHelperApp.swift`, `docs/USER_GUIDE.md`.
- **Do:**
  - in Settings → Remuxing, add "When a recording changes picture shape (MKV)" with three choices: Longest-running part (the default), First part, Ask for each file;
  - in the per-file sheet and the join check, list the shapes with their times and let the user choose;
  - pass `pictureShape` to the worker;
  - add a guide paragraph.
- **Accept:** the build passes; a Swift fixture for the setting's default and its migration (no stored value means Longest-running); an offscreen render.
- **Risk:** low.
- **Review:** yes, R7.
- **After:** P32.
- **Ships alone:** with P32.
- **State (2 December 2026):** built, not reviewed (R7). Settings → Remuxing has "When a recording changes picture shape (MKV)": Longest-running part (default; a missing or unknown stored value means this), First part, Ask for each file (`PictureShapeChoice` in `src/apple/TrimPlayer.swift`). The per-file sheet has a Picture shape picker listing the shapes with their times (the worker's inspection key `pictureShapes`, not read for files over 4 GB, `SHAPE_SCAN_LIMIT`); "ask" shows a pop-up list when the file is queued for MKV or WebM; the job carries `pictureShape` (`longest`, `first`, `choose:N`). Type-checked with the BuildApp.command flags; the setting's default, migration and the value sent to the worker are checked by a compiled Swift program (`tests/picture_shape_check.swift`, `tests/test_picture_shapes.py`). Not done: the "join check" listing, because joining clips of different shapes is not built (E.1 step 14); no offscreen render of the sheet; not launched or clicked.

**P34: broadcast guide details as tags**
- **Issues:** #71, #70; D-046.
- **Do:** E.1 step 11 (SDT, EIT, TDT and TOT to title, description, genre, channel and broadcast date; never overwrite a title). The unit tests use synthetic sections.
- **Accept:** as E.1 step 11.
- **Risk:** moderate.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** yes.
- **State (2 December 2026):** built, not reviewed (R7). `src/engine/broadcast_guide.py` reads the SDT (channel, provider), EIT (event name, short and extended text, kind from the content descriptor, start time) and TDT/TOT (clock, local offset) from the first 48 MB of a transport stream, chooses the event whose time covers the first clock time (else the running one, else the first present event) for the programme's service, and gives title, description, genre and date; `recording_details.guide_tags` keeps out anything the file already states (a title is never overwritten) or the channel names already give, and `copy_plain` writes them with the channel tags, reports them, and notes any that the format could not hold. Tested with sections built by hand (`tests/test_broadcast_guide.py`: times, text tables, event choice, a section over several packets) and a generated recording with those sections in front, to MKV, MP4 and MOV. Not tested: real broadcasts (ATSC PSIP is not read, only DVB; ISO 6937 accents beyond Latin-1; the first 48 MB only; EIT schedule tables are read but a recording that starts mid-programme uses the clock); a multi-programme file's per-programme guide is passed but not tested; the broadcast date is not written for the MKV `DATE_RECORDED` element specially (FFmpeg's `date` tag).

**P35: sidecar for data the output cannot hold**
- **Issues:** #87 F13.
- **Do:** E.1 step 12, with consent (D-032).
- **Accept:** the sidecar's packet hashes equal the source PIDs.
- **Risk:** moderate.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** yes.
- **State (2 December 2026):** built, not reviewed (R7). A transport stream's data tracks (codec type data: teletext, SCTE-35, timed ID3, KLV, other private data) are written to `<name> - data.ts` beside the new file by `keep_data_sidecar` in `copy_plain`, each on its source PID (`-streamid`), and checked by comparing the hash of each track's packets with the original before anything is published; a name already taken stops the job before publishing; the main file is removed again if the sidecar cannot be put in place. Setting: Settings → Remuxing "Keep data a copy cannot hold in a file beside it" (default on; job key `dataSidecar`); off leaves the data out and says so, as the owner's principle in metadata-and-formats E.2 settled (setting, default keep). Tested on a generated recording with a private data track (`tests/test_data_sidecar.py`); Swift type-checked, not launched. Not tested: real teletext, SCTE-35, timed ID3 or KLV tracks (FFmpeg names and handles them differently); picture subtitle tracks (DVB, PGS) are not sidecar data and keep their own routes; data in program streams and M2TS from discs; the sidecar of each programme of a multi-programme file (built, not tested).

**P35b: MKVToolNix in the app (#131, D-059)**
- **State (2 December 2026):** built, not reviewed (R8). `BuildApp.command` copies `mkvmerge`, `mkvpropedit`, `mkvextract` and Qt Core from the official macOS build (`/Applications/MKVToolNix.app/Contents/MacOS`, or the folder named by `MEEDYA_MKVTOOLNIX_BUILD`) into `Contents/MacOS/mkvtoolnix`, after checking the pinned version (`third_party/mkvtoolnix/VERSION`), Apple's signature on each file and the SHA-256 sums (`SHA256SUMS`); the payload is read only, never changed. Both local and `--release` builds include it (the release build was not run). The GPL text and `NOTICE.txt` (Qt, source offer) go to `Contents/Resources/MKVToolNix Notices`; the in-app Credits tab, README and guide say so. The worker (`choose_mkv_tool`, `mkv_tool_path`, `tool()` in `src/engine/remux_helper.py`) uses the bundled copy, unless an installed one (Homebrew, `/usr/local`, or the official app) reports a newer version; equal or older is ignored; the Run Log and Set Up Tools say which. Also found and fixed: the build's copy list had missed `picture_shapes.py`, `ts_segments.py` and `broadcast_guide.py`, so an app built after P30 could not start its worker; a test now compares the list with the worker's imports. Measured: a normal `BuildApp.command` build into a scratch folder passed (Swift, signing, `codesign --verify --deep --strict`); the bundled tools run with an empty environment (`env -i`, PATH `/usr/bin:/bin`) and report 103.0; the worker run from the built app's Resources picks the bundled copy; the added size is 22 MB. Tests: `tests/test_mkvtoolnix_bundle.py` (stand-in programs). Not tested: a release build or notarisation; a Mac with no Homebrew at all; Intel Macs (the pinned payload is arm64 only, as are the other bundled tools); the checksums were taken from the official app installed on this Mac and not compared with the project's published checksums; the source addresses in the notice were not fetched.

**R7: Opus review of P30 to P35.**

**P36: new input types**
- **Issues:** #71.
- **Files:** `src/engine/plain_copy.py`, `src/engine/remux_helper.py`, the Swift file filters, `docs/USER_GUIDE.md`.
- **Do:** metadata-and-formats D:
  - `.m2t .tp .trp .evo .evob .mod .tod .vro .wtv .f4v .divx .dv .nut .ivf .obu .av1 .w64 .rf64 .bwf`;
  - then `.mpls` through mkvmerge.
- **Accept:** the generated files of D, each to the outputs D lists as working.
- **Risk:** moderate.
- **Review:** yes, R8.
- **After:** R7.
- **Ships alone:** yes.
- **State (2 December 2026):** built except `.mpls`, not reviewed (R8). Accepted and listed in the app, the Info.plist and the worker: `.m2t .tp .trp .evob .mod .tod .vro .wtv .f4v .divx .dv .nut .ivf .obu .av1` (`.evo` was already) and the audio names `.w64 .rf64 .bwf`. They go through the existing plain copy, which decides by what the file holds, not by its name. Measured on generated files (`tests/test_new_inputs.py`, FFmpeg 9.0.2), each to MKV, MP4 and MOV: the transport and program stream names, F4V and DivX (AVI) work in all three; DV, VP9 in IVF, AV1 in IVF and OBU work in MKV, VP9 and AV1 also in MP4, and the rest are refused at planning with the plain "cannot hold ... without re-encoding" message (DV in MP4 and MOV, VP9 and AV1 in MOV); W64, RF64 and BWF work in MKV and MOV and are refused for MP4 (PCM); NUT works in MKV, is refused in MOV (FLAC) and stops at the check in MP4 ("Track 2 does not hold the same compressed data"), which is F12, left to P38. Not done: `.mpls` (Blu-ray playlist through mkvmerge). A playlist file written by hand was not recognised by mkvmerge 103.0, and no real one is at hand, so the route would be built blind; it needs the owner's playlist (E.1 step 13's own check) and is an issue. Not tested: `.wtv` (FFmpeg cannot write one; accepted on the earlier trial in the design), `.tod` and `.vro` as real camcorder or DVD-VR files (the copies are ordinary program streams under the new names), `.rf64` files over 4 GB, real DV tape captures, IVF and OBU from real encoders.

**P37: TV recordings in Joining, Metadata and the trim player**
- **Issues:** #71; D-045, D-048.
- **Do:** E.1 step 13, second half. Stage each TS-family clip to MKV before cutting or appending.
- **Accept:** `a43.ts` + `a43.ts` joined to all three outputs; a trimmed TS section; Metadata reads a TS file; the trim player opens one (Swift fixture).
- **Risk:** moderate to high.
- **Review:** yes, R8.
- **After:** P36.
- **Ships alone:** yes.
- **State (2 December 2026):** built, not reviewed (R8). Joining takes `.ts .m2ts .mts .m2t .tp .trp` (`plain_copy.TELEVISION`, `JOIN_INPUTS`): `stage_television_clips` copies each into a temporary MKV with `copy_plain` (checked, no re-encoding, data tracks not kept, a recording with several programmes refused) and the join, and the join check, work on those copies; the originals' revisions are still checked at the end and the original is never written. Metadata (`--metadata-inspect`) reads a recording and marks it read-only (`readOnlyReason`; no editable tracks, replacement not allowed); editing and Look Up & Tag are refused with the reason, and the Swift buttons are disabled. The trim player opens one (it decodes with FFmpeg; times count from the first picture). Swift: `MediaTypes.television` and `fileTabs` for the pickers, drops and Open With of Joining, Metadata and Properties; Advanced stays MKV, MP4 and MOV. Measured (generated MPEG-2 and AC-3 recordings; `tests/test_television_joins.py`, `tests/test_trim_player.py`): `a43.ts` plus a copy of it joined to MKV, MP4 and MOV with twice the pictures and the same tracks, no temporary folder left, sources unchanged; a section of 1 s to 3 s from a recording joined to MKV and MP4 as 2 s; a recording after an MKV clip; the several-programme refusal; the join check; Metadata reads one (3 tracks, none editable); the trim player (Swift check program, 75 pictures, first picture at 0, no helper left). Not tested: real broadcast recordings, M2TS discs with PGS in Joining (the temporary copy takes a recording's tracks as the plain copy does), very large files (the copies need space; the check before a join copies too, so a big recording is copied twice), a recording whose sound or picture starts at different times, the app's windows (no launch; Swift type-checked only). Not done: editing or tagging a recording in Metadata (a tagged copy), program streams (VOB, MPG) in Joining.

**P38: joining across picture shapes (MP4 and MOV only), and one remaining fault**
- **State (2 December 2026):** built, not reviewed (R8). F7 (#81) was done earlier (D-056). F12 (#86): the cause was measured: NUT ends its sound with an empty packet, and FFmpeg's MP4 writer then drops the last real packet (252 bytes of 50 882 in the fixture), so the check refused it; the copy now goes through a temporary MKV, which holds every packet, after the temporary copy is proved equal to the source track by track (`tests/test_new_inputs.py`). Step 14 (D-089): clips that differ only in picture shape (`shape_only_differences`) join into MP4 and MOV by `join_across_shapes`: each clip into a transport stream, put end to end by FFmpeg's concat with every packet counted (`copy_spliced_shapes`), then the ordinary copy writes one description for each shape (D-087). Measured (`tests/test_shape_joins.py`): 4:3 and 16:9 clips in MPEG-2 and in H.264, in MKV, to MP4 and MOV: two descriptions, picture count equal to the clips' total, `pasp` 16:15 and 64:45, Apple's reader follows the change and decodes (shapecheck); television recordings `a43.ts` and `b169.ts` to MOV the same way (P37 stages them); MKV refused with the reason; start and end times refused with the reason; the join check says ready for MP4; clips that differ in anything else are still refused. Not done: start and end times, chapters, subtitles, other tracks and PCM sound across a change of shape (refused, nothing saved); the join across shapes does not use the join's sound placement at join points (it is the copy of the end-to-end stream, as P30), so sound at each join is checked only as the copy checks it; HEVC (the route is the same, not run here); real recordings; the app's windows. Not tested: clips with different frame rates or sizes (refused or not by the copy's own checks, not run).
- **Issues:** E.1 step 14; #81 F7 (done early); #86 F12.
- **Do:**
  - E.1 step 14, after P32's Apple check;
  - F7: done early (D-056);
  - F12: investigate FLAC from NUT to MP4, then fix it or refuse it at planning.
- **Accept:** `a43` + `b169` to MOV with each part's shape kept; the F12 case.
- **Risk:** high (step 14).
- **Review:** yes, R8.
- **After:** P32, P37.
- **Ships alone:** yes.

**R8: Opus review of P36 to P38.**

### Block G: documents, scans and release

**P39: documentation and tracker sweep** (Haiku or Sonnet, then a short Opus check)
- **Files:** `docs/USER_GUIDE.md`, `docs/PROJECT_PLAN.md`, `docs/HANDOFF.md`, `docs/decisions/README.md`, `docs/plans/*` (terminal lines), `README.md`.
- **Do:**
  - every changed function has its guide topic (D-039);
  - PROJECT_PLAN has one section for this run that points here;
  - HANDOFF is rewritten to one screen;
  - each finished plan gets a terminal line ("built in `<commits>`") and moves to the history folder;
  - every touched issue has a comment and a correct label, and done issues are closed with the done label;
  - new issues for everything deferred (at least: Opus pre-roll; the parts of #67 left; MKV sound priming at join points in non-FFmpeg players);
  - the decision register is checked against the code and the instruction files.
- **Accept:** `check_decisions_recorded.py`, `tests/test_user_guide.py`; no open issue left with a stale status label (a `gh issue list` check).
- **Risk:** low.
- **Review:** short Opus check of the register against the code.
- **After:** R8.
- **Ships alone:** yes.
- **State (2 December 2026):** built, not reviewed (the register check of 2 December 2026 was acted on in the #197 fixes: D-091, notes on D-049 and D-090). Done: the guide has "What this release does and its limits" and corrected sentences (television recordings in Joining, picture shapes, Metadata, the data sidecar setting); PROJECT_PLAN has one section for the run; HANDOFF is one screen; the finished designs and the triage table moved to `plans/history/` with a terminal line each (the three designs left a one-line stub at the old path because decision records and code comments name them); every issue touched in the run has a comment and a status label (none closed); new issues #187 to #196 for deferred items; the register check is [register-check.md](register-check.md) (drift in D-090, D-049 and D-087, and status lines). Not done: the full suite was not re-run (docs only).

**P40: security and code-validity scans, with fixes until clean.** Section 5. Opus triages the findings, Sonnet fixes them, and only the fixed checks are re-run, for at most three rounds. **Done 2 December 2026, not reviewed:** three real findings fixed (XML entities `5d8a7c2`, asserts that carried work `a2f475f`, catalog redirects `6c95902`), the rest triaged as false positive or style (#184). Report: [security-scan-report.md](security-scan-report.md).

**Fixes from the R15 review of the #185 fixes (#197), 2 December 2026, not reviewed:** a join refuses a clip whose chapters FFmpeg would lose (out of order, or fewer listed than stored), and the FFmpeg fallback no longer saves a join that MKVToolNix verification refused for chapters (`80538ed`); a remux of an MKV to MP4 or MOV compares the stored chapter count with FFmpeg's, before anything is written, and refuses when MKVToolNix is missing or cannot read the chapters (`3878c6a`); a hole inside a clip's AAC, AC-3, E-AC-3, MP3, MP2 or DTS sound is refused in MP4 and MOV joins, naming the clip, from the packet times and leaving out the first two packets (`807a07c`, #186); catalog redirects refuse an at sign in the address and compare ports (`5a41c36`). Tests: `tests/test_review_197.py`, and the 237 tests of the join, chapter and sound files passed. Decision D-091 settles the first-chapter note (D-090 in part). Left: the sound-hole check covers the whole clip, including a part outside the chosen section; a subtitle running past the video still gives a misleading PCM message (the clip end is the file's); `safe_xml` still accepts element and attribute-list declarations (harmless).

**Bundles of [issues-187-196.md](history/issues-187-196.md), 2 December 2026, all not yet reviewed:** B1 parser fuzzing (D-092), B2 join speed (D-093), B3 Opus pre-roll in MKV (D-094), automatic notarisation (D-095), B5 program streams in Joining (#192, D-096; generated MPEG-2 files only, DVD sets with IFO files are #202). B4 HDR10 in joins and H.264 (#193, D-097; the first clip's values no longer written for a whole MP4 or MOV join). B6 joins across picture shapes through the ordinary join (#191, D-101; gate passed on generated H.264 and HEVC, 2 December 2026; MP2 into MP4 refused early, #203, D-099; setup-data-only differences are not a shape change, #204, D-100; review R17 fixes, #206). B7 and B8 (#195, #208, #209) done 2 December 2026, not yet reviewed (D-102, D-103, D-106, D-107; leftovers #214). Review R18 of B6 found two serious faults, fixed (D-104). Owner rule on picture-shape and active-format signals recorded (D-105, #213). A platform-neutral [resume-guide.md](resume-guide.md) lets another model or tool continue the run (2 December 2026).

**R9: final Opus review** of the whole run (`2d8c902..HEAD`), with the full tests and a normal build. It looks at joins end to end, everything that writes or replaces files on disk, and every subprocess call that takes a user's path.

**P42: loss notice, audio companions and main-window settings (#217, #218, #219, D-109). P1-A (loss items in the worker, D-113, D-114), P2-A (audio companions in the worker, D-109), P1-C (loss dialog in the app) and P2-B (companion settings in the app) built 2 December 2026, not reviewed; the rest designed, not built** (Opus design of 2 December 2026: [ux-design-217-219.md](ux-design-217-219.md), section "Builder packages"). Packages, in order, one builder at a time: P1-A loss items in the worker; P2-A companions in the worker; P3-B inspection facts; P3-A main-window groups; P2-B companions in the app; P1-C loss dialog; P1-B chroma location write-back; P3-C second wave; P-DOC guide and decisions (D-113 to D-115 to be recorded with the packages; D-109 is recorded). P1-A and P1-C ship together, as do P2-A and P2-B. Each is reviewed on Opus. P2-A (worker only, no Swift change; the new job field `speaker_fallback` is optional and defaults to FLAC plus ALAC 7.1 wide) is built. **P1-C and P2-B (Swift) are built, not reviewed, and were built before P3-A and P3-B** (the order in the design had them after; they use the current main window, and P3-A will move the controls without changing their rules): new files `src/apple/LossNotice.swift` (items, severity order, summary, remembered choice, the list view and the dialog) and `src/apple/CompanionPlans.swift` (the setting and the wording of the worker's plans), both in the `BuildApp.command` source list; `tests/test_loss_notice_p1c.py` with `tests/loss_notice_check.swift` (the rules are compiled and run on the worker's real output for generated files; no dialog was opened and no app was launched). **Review fixes of 2 December 2026 (commit `b57dbe1`, not yet reviewed):** the join check sends `keepsAll` (the other formats that keep every detail) and the dialog says "X keeps all of them" only for those; text from a file's own tags is escaped in the stop message and the agreed list and the app keeps only the first stopped-job line; the review says the Trash would hold the only copy; a never-agreeable detail is never sent and offers no Continue; same-named files in different folders stay apart; rows cut at 500 characters; the queue does not count a stopped job as finished; Edit Options shows the MOV reason and the Lossless copies section for FLAC alone; tests `tests/test_review22.py`. Left as issues, not built: #222 (the row can name a different ALAC source than the job) and #223 (the Advanced path can continue past a never-approvable loss). Next are P3-B, P3-A, P1-B and P3-C. The Opus review of P1-A and P1-C together, and of P2-A and P2-B together, is still to be done; both pairs ship in one build. Not built: separate builders do it package by package. **R9 part A fixes (3 December 2026, #224, not yet reviewed):** osascript values after `--` (`c2efa33`), the shared `.plexmatch` merged with real line breaks and every existing line kept (`b754f70`), spliced parts named part01.ts (`3716382`), attachment values to mkvpropedit in a JSON options file (`e316aa7`), the lossless encoder run inside its folder (`f76259d`), old `.meedya-job-*` folders named in the Run Log, never deleted (`38a5e3d`), a plain message for a backslash in caption paths (`f88b148`); tests `tests/test_review_r9a.py`. R9 part B fixes (same day, #224, not yet reviewed): fra/fre and similar tags count as one language in a join check; FLAC written by MKVToolNix passes the continuity check; an HEVC MKV that leaves its colour to the video saves as MP4 or MOV; the keeps-all list runs each format's refusals; the stopped-job line carries a per-run token and progress text is cleaned; clearer refusals for attached files and a subtitle across a cut; the 32-bit note. **R9 re-check fixes (3 December 2026, #224, not yet reviewed):** all 20 two-code ISO 639 languages (Czech ces/cze and 16 more) count as one language, from one shared list (`9dc0891`); the keeps-all list no longer offers MKV for clips of two picture shapes (`ac3312f`); U+2028, U+2029 and U+0085 are escaped in worker text and the failure message and traceback are cleaned (`d43ac63`); tests `tests/test_review_r9c.py`.

**P41: release build.** Section 7. **State (2 December 2026):** release candidate v0.20.0 build 65 built at `9500beb`, checked and copied to the main checkout's `build/release/`; not through R9, not notarised, not published, no tag; not yet reviewed. Details in HANDOFF. **Notarisation (2 December 2026, D-095):** `--release` now signs with the hardened runtime and notarises and staples automatically when a notarytool profile (`MWBMPartners-Notary` or `MEEDYA_NOTARY_PROFILE`) is stored on the build Mac; otherwise it prints NOT NOTARISED. Tested with stand-ins for Apple's tools and a hardened-runtime normal build in a scratch folder; no real submission was made, and the build 65 candidate was not rebuilt. **State (3 December 2026):** v0.21.0 build 68 was built at `a195d77` (build ID `20261203-180306`), notarised (submission `24e7dc37-8cd9-4063-8619-ce760a1f4104`, Accepted), stapled, checked from a fresh unpack, and published the same day as the GitHub pre-release v0.21.0-build68 (D-134, issue #291); ZIP SHA-256 `9ab3cbb7fa2244444f49a9a1e49df159c0b2ca178bcd6b5e730f78a72b594061`. Not through a final review; no final release.

---

## 5. Security and code-validity scans (P40)

**Already installed, used as they are:**

| Tool | Version | Run on |
|---|---|---|
| gitleaks | 8.30.1 | `gitleaks git --redact -v .` (whole history), then `gitleaks dir --redact .` (working tree, which takes in the untracked files) |
| ShellCheck | | `shellcheck -s bash -S warning BuildApp.command Launch.command src/apple/build_fdk_ffmpeg.zsh` as advice, because all three are zsh scripts, which ShellCheck refuses by default. Also `zsh -n` on each, which must pass. |
| SwiftLint | 0.65.1 | `swiftlint lint --strict` is too noisy at first, so run `swiftlint lint --reporter json src` and fix every error-level finding. Fix warning-level correctness findings: `force_cast`, `force_try`, `force_unwrapping` where a crash is possible on user data, and the `unused_*` rules. Style warnings become one issue. |

**Needs no installation:**

- `clang --analyze -Xanalyzer -analyzer-output=text src/engine/compact_flac.c src/engine/pgs_images.c` (Xcode);
- `swiftc -typecheck` warnings from the normal build, each looked at;
- `python3 -X dev -W error -m compileall -q src tests`;
- the full unit tests;
- `codesign --verify --deep --strict` and `plutil -lint` on the built app.

**To install, in an isolated folder** `~/Projects/Coding & Development/Build Infrastructure/Cache/Python/security-scanners/` (a `python3 -m venv` there; nothing global; pip run with `PIP_DISABLE_PIP_VERSION_CHECK=1`). Record the exact versions in the scan report.

- **Ruff** (MIT): `ruff check --no-cache --select F,E9,B,S,PL src tests`.
- **Bandit** (Apache 2.0): `bandit -r src -f json`.
- **Semgrep Community Edition** (LGPL 2.1), with rules from a local clone of `semgrep/semgrep-rules` at a recorded commit (the Semgrep Rules Licence allows internal use). Run it as `semgrep scan --metrics=off --disable-version-check --config <clone>/python --config <clone>/bash --config <clone>/c src BuildApp.command Launch.command`, with `SEMGREP_SEND_METRICS=off`. Never use `--config auto` or the registry, which need network access and send metrics. Nothing is uploaded: these tools run locally. Pip and git download only the tools and the rules.

**Not used:**

- **CodeQL 2.27.4** (licence; section 2 point 7).
- **osv-scanner** and **pip-audit**: the worker uses only Python's standard library, and the repository has no dependency manifest, so there is nothing for them to read. The bundled tools (FFmpeg, MKVToolNix, MediaInfo, dovi_tool, hdr10plus_tool) are listed with their versions in the release record instead.

**Areas for a manual security read on Opus:**

- every `subprocess` call that takes a user's path (no `shell=True` today; keep it that way);
- temporary and staging folders, `publish_file`, replace-and-Trash;
- catalog network calls and keys: no keys in logs or run logs, and TLS left at its default;
- Keychain use;
- parsing of untrusted boxes, EBML and transport-stream packets (bounds checks in `library_metadata`, `mp4_edits`, `recording_details` and the new TS parsers).

**"Clean" means:**

- gitleaks: no findings, or each one shown to be a false positive and listed with its reason in `.gitleaksignore`;
- Bandit: no High; each Medium fixed or explained in a code comment;
- Semgrep: no ERROR;
- Ruff: no F, E9 or B finding; S findings handled as Bandit's;
- ShellCheck: no warning or error, apart from zsh-only false positives that are listed;
- SwiftLint: as in the table above;
- the clang analyzer: nothing;
- the tests and compile pass.

The findings and their triage go in the run's scan report, and anything left becomes issues.

---

## 6. What cannot be verified on this Mac, and needs the owner

- **H.264 B-frame lead-ins in QuickTime Player** (section 3): whether the picture freezes at a join, after AVFoundation's reader stalled on some decodes (exact-starts E17 h). Two test joins from P04c.
- **The hold at joins** (exact-starts 4.12): whether a held picture of up to about 0.1 s at each join is noticeable in normal viewing. Measured, not watched.
- **Watching and listening:** QuickTime Player's window, IINA, VLC, Infuse, Plex and TVs. This includes sound at join points in players other than Apple's, MKV re-compressed sections on TVs, and lead-in seams in VLC. Builders check decoded pictures and sound with FFmpeg and AVFoundation only.
- **The app in use:** clicking through the trim player, the picture-shape setting and chooser, the programme chooser, drags from Finder, and keyboard focus (#68). Builders check by building, Swift fixtures and offscreen renders.
- **Signing and first run:** notarisation (not done by the build), Gatekeeper on a clean Mac, first-run tool setup, and real Keychain prompts after an update (#56).
- **Real recordings that cannot be generated here:**
  - broadcast TS and M2TS with splices and programme-table changes;
  - Blu-ray `.mpls` playlists, DVD VOB with IFO files, and TrueHD with an AC-3 core;
  - Dolby Vision profiles 5, 7 and 8.4 with real RPU data, and MV-HEVC spatial video;
  - Apple Immersive Video, ASAF and teletext (no decoder here);
  - camera and iPhone MOV-to-MP4 (#57).
- **Owner-only actions:** merging pull request #61 and then the branch, tags, release uploads and notarisation.

---

## 7. Release build (P41)

1. **Before starting:** R9 and P40 are clean, the tree is clean, and HEAD is pushed to `feature/audio-formats`.
2. **Version:** by D-004 new functionality raises the minor version and fixes raise the patch version; `CFBundleVersion` is the next build number (the last built is 84, version 0.33.0). Set both in `BuildApp.command` and commit "release candidate v<version> build N (no tag)".
3. **Build** in this worktree, by the README section "Build and publish a GitHub release":
   - MediaInfo is reused from `build/MeedyaMuxer.app`, or `MEEDYA_MEDIAINFO_BUILD` is set;
   - MKVToolNix is taken from the official DMG named by `MEEDYA_MKVTOOLNIX_BUILD` at the pinned version (104.0 after Q1);
   - `dovi_tool`, `hdr10plus_tool` and `librsvg` must be present;
   - run `./BuildApp.command --release`. This writes `build/release/MeedyaMuxer.app`, the local ZIP, and (when notarised) `MeedyaMuxer-<version>-build<N>-macOS-arm64.dmg` with its `.sha256` **in this worktree** (D-135: the DMG is built from the stapled app by `tools/make_dmg.zsh`, then signed, notarised, stapled and checked, including the app inside it).
4. **Checks** (README, "Before publication"):
   - extract the ZIP into a new temporary folder;
   - `codesign --verify --deep --strict`, and the version and build ID with PlistBuddy;
   - confirm that the FDK encoder is not in the archive;
   - run `--setup-tools` and the README smoke test (two generated clips joined into MP4) from the extracted app;
   - the smoke-test MP4 is fast start (`movie_layout`);
   - the build log shows the Qt symbol check passed;
   - the Qt Core version is recorded in the notarisation record file;
   - record the signing identity, and record that the build is not notarised.
5. **Into the main checkout's `build/release/`** (`../MacRemuxHelper/build/release/`, git-ignored):
   - list what is there, with size, SHA-256, and the app's version and build ID, so the replaced build is recorded in the handoff line;
   - copy the new app, DMG, `.sha256` file, ZIP and notarisation record in with `ditto`, then replace the older build's files with them (D-137: `build/release/` holds only the newest build; no `previous-<version>-<build>/` folders are made any more, because every build is on GitHub as a pre-release, D-134). Check that the new files are complete (SHA-256 of the DMG equals its `.sha256` file) before the older ones are removed;
   - **before replacing anything (D-138):** check the older build is published (`gh release view <tag>`, SHA-256 of the DMG and ZIP equal the local files) or is a NOT NOTARISED build the owner agreed to discard; if not, keep it in `build/release/` under its own file names and only add the new build;
   - **the plus copy (D-333):** build with `MEEDYA_FDK_BUILD=<main checkout>/build/tool-builds/fdk`, then replace the
     main checkout's `build/release/MeedyaMuxerPlus/` with the build worktree's one. Check the build output has no
     "Plus copy was NOT made" warning. Never upload or package it;
   - leave `build/previous/` alone: it keeps unpublished builds (D-332);
   - record the SHA-256 values in HANDOFF.
6. **Publish in the channel the source branch decides (D-134, D-175).** Only when the build is notarised (app and DMG) and the checks above passed (a NOT NOTARISED build is never published). Write a plain-English notes file (what is new, checks run, not tested, source commit short hash, and the D-145 sentence from the README's publishing paragraph), then run `tools/publish_release.zsh --dmg <dmg> --notes <notes> --commit <full sha> --checks-passed --dry-run`, read the channel, tag and `gh release create` command it prints, and run it again without `--dry-run`. `main` gives a full release (latest), `alpha`, `beta`, `release-candidate` and working branches give pre-releases; tags are `v<version>-build<N>` plus `-alpha`, `-beta` or `-rc` for the channel branches (see `docs/RELEASE_CHANNELS.md`). The script refuses on a dirty tree, an unpushed commit, a record that does not say app and DMG are notarised, a checksum mismatch or an existing tag; it uploads only the DMG and `.sha256` (D-135) and downloads the DMG back to compare its SHA-256. Compare that value with the handoff. First done for v0.21.0-build68 (source `a195d77`) by hand; the script is tested (`tests/test_publish_release.py`) on a stand-in repository and has not yet published a real release.
7. **Still the owner's approval each time:** a pull request or merge, a push to `alpha`, `beta`, `release-candidate` or `main` (D-176), making the repository public, and deleting releases or tags. HANDOFF names the published build, its checks and what waits on the owner.

**Internal test build (D-383, #563).** `tools/make_test_build.zsh` does the whole internal test build from a clean checkout: it tests the `MWBMPartners-Notary` profile first, runs `./BuildApp.command --release` with `MEEDYA_MEDIAINFO_BUILD`, `MEEDYA_MKVTOOLNIX_BUILD`, `MEEDYA_IAMFDEC_BUILD` and `MEEDYA_FDK_BUILD` (from the environment, or the folders under the main checkout's `build/tool-builds/`), re-signs a scratch copy of the Plus app and notarises it with `tools/notarize_release.zsh`, checks both apps (the normal one from the mounted read-only DMG), and only then replaces `MeedyaMuxer.app` and `MeedyaMuxerPlus.app` in the main checkout's `build/test/`. `--dry-run` prints every step and command and runs none. It publishes nothing; tested on stand-in tools only (`tests/test_test_build.py`).

---

## 8. The next packages to hand out

Superseded (3 December 2026): this list dated from 1 December 2026 and is finished. What is next is in `docs/HANDOFF.md` and the tracker; the older packages are history.

## Added after the plan was written (1 December 2026)

These join the queue; the orchestrating session orders them.

- **A1 · Auro-3D detection (D-051, #38).** Decode a few seconds of each lossless candidate track (TrueHD, DTS-HD MA, FLAC, ALAC, 24-bit PCM) with FFmpeg to 24-bit samples and look for the Auro-Codec block pattern in the low bits, accepting a block only when its checksum matches. Source of the method: the MIT-licensed detector at github.com/cinema-ONE/auro3d-detector (read its LICENSE and that of its upstream before reusing code; credit it). Only 24-bit, unaltered samples can carry it. Run it where conversion could be offered (join check and remux inspection), show which track was detected ("Auro-3D detected: track 2"), remove the tick box, add a right-click "Treat as Auro-3D" that lists the clip's lossless audio tracks to choose from (D-052). The job and join-check messages carry the choice as a list of track numbers per clip, replacing the one yes/no per clip (`auro`, `mark_auro_tracks`), and only the named tracks are protected. Name-based detection stays. Any detection error means "not checked", shown as such, never "not Auro-3D" silently. No Auro-3D sample is available here, so positive detection is unverified until the owner supplies one: say so in the guide and the issue. Opus review required.
  - State (2 December 2026), validation: validated read-only on one real sample (the owner's Auro-3D sample, a 4K Blu-ray rip, MKV, kept downloaded; no network transfer). Two 24-bit DTS-HD MA 7.1 tracks (Auro 13.1) were detected from the first part (0.10 s each); a TrueHD Atmos track was not found after five parts. An independent port of the public method agrees (239 valid blocks per channel per 5 s; layout code 62). FFmpeg decodes DTS-HD MA bit-exactly. Whole check 1.44 s, about 0.24 GB read. Excerpt tests: 24-bit PCM and FLAC copies detected; 16-bit, gain, downmix and resample not found. MediaInfo 26.10 shows nothing. Found: an FFmpeg chapter message gives a false 'not checked' in some MP4/M4A files (#216). Unverified: LPCM carriers, other layouts, the real app window, an end-to-end remux. Supersedes the earlier 'not validated, cloud drive' state.
  - **State (1 December 2026):** stopped before any code, waiting for the owner (#38). Both detectors carry MIT licences, but the method and tables in cinema-ONE/auro3d-detector come from almirus/Orua-D3, whose own source names functions, a source file and a memory address of what appears to be a proprietary Auro decoder, and calls itself reverse-engineered, with possible third-party rights. The licences therefore do not clearly allow reuse. MediaInfoLib merged detection from the same author on 10 November 2026 (pull request 2531, after MediaInfo 26.10), in a BSD-licensed project. Nothing was reused.
  - **State (1 December 2026), manual half:** built, not reviewed (Opus review required): the right-click "Treat as Auro-3D", the line on the clip row, the per-track `auro` list and name-based detection. The tick box is gone. Automatic detection, and so any "detected" or "not checked" label, is not built and still waits for the owner (#38). Follow-up: #150.
  - **State (1 December 2026), detection (D-066):** built, not reviewed (Opus review required). The third-party method is copied as D-066 directs, in `src/engine/auro_detect.py`; notices in `third_party/auro3d/NOTICE.txt` and in the app; swap for MediaInfo's is #153. Differences from this item: all lossless tracks of 24 bits or unknown depth are examined, not only the listed formats; three consistent blocks are needed (upstream accepts one); parts are read at several places. Choices applied from D-012 and this item, listed so they can be checked: detected and name-recognised tracks cannot be switched off; a remux refuses lossy copies, lower-precision copies and ALAC replacement of them (#150), and does not offer to remove such a FLAC track; a track that is "not checked" is shown and logged but not protected unless named or chosen. Real material is unverified.
  - **State (1 December 2026), unchecked tracks (D-069) and review fixes:** built in `9e479d2`, not reviewed (Opus review required). A track that cannot be checked is protected while the setting **Protect tracks that can't be checked** (Settings, Audio; on by default) is on; what the list showed travels with join and remux jobs. A decode error, an unexplained short read or lossy decoded sound now gives "not checked" (the review's serious finding). New names and hand-paired join titles keep an Auro-3D name. This replaces the "not checked is not protected" choice listed above. Smaller points: #161. DTS-HD MA and real Auro-3D material are untried.
- **A2 · Ordinary tags refused on MP4 remux (#100).** Serious; ahead of the join packages.
- **A3 · Keep the replaced front cover (applied from D-044 and the keep-both principle).** When a supplied poster becomes the front picture in an MP4, MOV or MKV package, the old front picture stays as a further picture with its name and description.

Picture-shape and active-format signals (D-105, #213, #215). Measured 2 December 2026 on generated MPEG-2, H.264 and HEVC files: copying into MKV, MP4 or MOV keeps every in-stream shape change and every AFD byte for byte, and FFmpeg's decoder reports them per frame even from MKV; the MKV container still declares one shape. Gaps to fix, in order: (1) find shape changes in MKV, MP4 and MOV sources from the raw stream, not from ffprobe's per-frame value, which shows the container's; (2) carry each sample description's shape and setup data when an MP4 or MOV input is saved again; (3) give lossless HEVC runs the shape of their own source pictures; (4) compare per-frame shape and AFD in every copy check; (5) re-write AFD and per-section shape after any step that re-encodes, then verify, else say so. Re-writing was proved on a generated H.264 file with pictures unchanged. Not verified: real recordings; players other than Apple's reader and FFmpeg.

Access-unit delimiters (H.264 type 9, HEVC type 35) and filler data (types 12 and 38) dropped by mkvmerge are not a functional loss for playback (D-108); FFmpeg's transport-stream writer puts delimiters back but nothing makes filler again, so a constant-bit-rate file is no longer constant and not byte-identical (D-111, review R19-A); B2's passthrough retry keeps packets byte-identical where feasible.

- **Chapter editor and release items (2 December 2026).** Plan, packages and acceptance checks in `docs/plans/history/chapter-editor-and-release-items.md`; order as in its section 7; it follows the existing queue, except Q1. Issues #225 to #234. **Owner answers of 2 December 2026:** Q1 move to MKVToolNix 104.0 (D-118), Q2 no FDK offer (D-117; K1 and K2 are not built); D-116 and D-119 recorded. **Q1 built (2 December 2026, not yet reviewed):** `third_party/mkvtoolnix` pinned to the official 104.0 arm64 download (team H4MM26UAYB verified, SHA-256 of the DMG equals the published value, Qt Core 6.11.2), and `BuildApp.command` runs `tools/audit-checks/check_mkvtoolnix_qt_imports.py` before copying the programs; tests `tests/test_mkvtoolnix_bundle.py`. The full `BuildApp.command` was not run; its MKVToolNix block was run alone against the mounted official app into a scratch folder and passed. **F1 and F2 built (2 December 2026, not yet reviewed):** see the last section of `docs/PROJECT_PLAN.md`; the next candidate build must check that its smoke-test MP4 is fast start (section 7). **D-120 (2 December 2026):** the chapter editor creates editions and nested chapters; MP4 and MOV keep only the first edition's top-level chapters and list each omission; the plan's sections 6.1, 6.2, 6.5, 6.6 and 6.10 and packages C1, C3 to C6 are updated. **After the next release build (owner, 2 December 2026):** bring the documentation fully up to date, and clean up or merge the surplus worktrees; the lead does this, by dry run first, each worktree clean and fully pushed (candidates: MacRemuxHelper-hdr-merge, MacRemuxHelper-apac-main after PR #61; MacRemuxHelper-swift-port is kept; MacRemuxHelper-apac is active). No cleanup was done by the builder.

- **Web-optimised review fixes (3 December 2026, #225).** The Opus review of F1-F3 found S1 (a rewrite lost permissions, flags and Finder tags and comments; fixed with `library.copy_file_attributes`, also used by `replace_verified_source`; `tests/test_web_optimised_attributes.py`) and S2 (`make_fast_start` now refuses `saio`, `iloc` and non-self-contained `dref` and the file is kept; `tests/test_fast_start_refusals.py`). Also: damaged-index faults give "kept" with a reason, and the new file and its folder are flushed before and after the swap. Each test fails on the parent commit. Left as issues #235 to #237. Still owed: a re-check by Opus of these fixes, and one fresh full test run.
- **Chapter editor worker side (3 December 2026).** Packages C0 to C5 of `docs/plans/history/chapter-editor-and-release-items.md` are built, not yet reviewed (C3 and C4 each need their own Opus review): measurements and D-121 (plan section 11), the model, readers, checks and worker commands, import and export with fuzzing, saving in MKV, WebM, MP4, M4A, MOV, MP3, FLAC and Ogg through a staged copy, and edited chapters in a remux job. Not built: C6 and C7 (Swift editor and player) and C8 (guide, settings, README). Deferrals #241 to #246. Tests: `tests/test_chapters_model.py`, `test_chapters_import.py`, `test_chapters_save_mkv.py`, `test_chapters_save_mp4.py`, `test_chapters_into_outputs.py` and the chapter targets in `tests/test_fuzz_parsers.py`.
- **Chapter editor app side and worker review fixes (3 December 2026).** C6 (window, tree, menus, details, checks, undo, import, export, save, entry points), C7 (`ChapterPlayerView` over `TrimModel` and `ClipTimeline`, `SoundTimeline`) and C8 (guide topic, shortcuts, settings line, README, PROJECT_PLAN) are built, not yet reviewed; the window was never launched or clicked, and nothing was played. Verified: every app Swift file type-checks and an optimised link of the BuildApp.command source list succeeds in a scratch folder; `tests/test_chapter_editor_contract.py` builds the model with `tests/chapter_editor_check.swift` and runs it on the worker's real `--read-chapters`, `--check-chapters` and `--save-chapters` output (MKV with several sets, a playlist set, MP4), including a real save into a folder standing in for the Trash. Before the UI, the Opus review of the worker side was fixed first, each with a test that fails on the old code: language codes, MP3 and FLAC tag preservation (`src/engine/chapter_sound.py`), the unmatched MP4 chapter-language track, and smaller findings. Deferrals: #247 to #252. Human check: #253. Next: Opus review of C3, C4, C5 fixes, C6 and C7; then R-final and P42.

- **Chapter editor review fixes (3 December 2026, not yet re-reviewed).** The Opus review of `f06bdbe` (full suite 1369 OK, 4 skipped, 42 minutes) found four serious faults, fixed in three commits after it, each with a test that fails on the old code (proved against a scratch copy of the old source for the Python ones; the Swift undo crash was reproduced with the reviewer's harness, exit 139, on the old code): (1) Undo after closing a tab crashed, now one undo list per tab, cleared on tab close and when the editor goes away (`tests/test_chapter_editor_session.py`, `tests/chapter_session_check.swift`); (2) edits during a save were lost, now the list is locked while saving or checking, a reread keeps newer edits, Close and quit are blocked or asked, every saved file refreshes Metadata; (3) MP3 pictures and links now follow their chapter's CHAP frame (`id3Element`, `id3` on the chapter), copies and non-MP3 outputs are listed as losses (`tests/test_chapters_sound_review.py`); (4) an MP3 with no tag can get chapters. Small fixes with tests in `tests/test_chapters_review_fixes.py`. Not tested at run time: the Cmd-Z menu routing, the 900 KB guard on the remux job (Swift, type-checked only), and the window locking (never clicked). Filed: #254, #255, #256. Whole suite after the fixes, one `discover` run with scratch HOME and TMPDIR: 1386 tests, OK, 3 skipped, 46 minutes. Next: Opus re-check of these commits, then the click-through (#253).
- **Chapter editor re-check fixes (3 December 2026, not yet reviewed).** Two narrow fixes from the Opus re-check of `c69e167` (full suite 1386 OK, 3 skipped at that commit; not re-run since): (A) `chapter_sound.chapter_frames` uses the same-millisecond fallback only when no row carries a frame id, so a new chapter (the app sends no id) no longer picks up a deleted chapter's picture and link; `copy(of:)` in `src/apple/ChapterModel.swift` drops `id3Element` from copies (the parts list stays, so the loss warning names the copy); tests in `tests/test_chapters_sound_review.py` (two fail on the old Python) and `tests/chapter_editor_check.swift`. (B) Quitting or closing is blocked only while a save or the check before using the list runs (`ChapterSession.locked`); the quit alert names what is running and offers Quit Anyway; a tab that is only reading closes and its helper is stopped (`ChapterWorker` now tracks its processes); `tests/chapter_session_check.swift` mode `stop` runs a hung fake helper (fails on the old close rule). The claim that Quit Anyway is safe rests on `job_control.unstoppable()` holding back the stop during the swap-in step of `--save-chapters` and on saves working in a staged copy. Not tested: the real alert and buttons (never clicked), a real save stopped part-way. Filed: #257 to #264. Next: Opus re-check, then the click-through (#253).

- **Edits follow the web-optimised setting (3 December 2026, D-122, #265, not yet reviewed).** Chapter saves (`chapter_save.stage_quicktime`), Metadata Save Changes (`layout_step` now follows the setting; a fast-start source still stays fast start) and title edits (`edit_mp4_titles` runs the same step on its staged copy) make the result fast start when `MEEDYA_WEB_OPTIMISED` is on, after the room check; no room or a file that cannot be rewritten keeps the layout with a Run Log line; off keeps the layout. New `tests/test_web_optimised_edits.py` (15 tests; 9 fail on the parent commit's source, run from a scratch copy); three old tests that asserted the old rule were changed to run with the setting off. Focused run (scratch HOME): test_fast_start*, test_chapters_save_mp4, test_metadata_editor, test_review_173, test_web_optimised_*, test_guide_text_181, test_user_guide: 117 tests OK, 1 skipped. Full suite not re-run.

- **Chapter pictures and language tags (3 December 2026, owner answers Q-A1 = no chapter pictures in MKV, Q-B1 = `elng` only when a tag says more than its three-letter code).** Plan, facts, packages and acceptance checks in `docs/plans/history/chapter-pictures-and-language-tags.md`; issues #266 to #274. Landed so far (not yet reviewed): **LT0** (MKV saves of en-ZA, zh-Hant-TW, yue, sh, hbs): the save check ignores `ChapterLanguage` and `ChapterCountry` where a BCP 47 element is present and compares that element in RFC 5646 case; tags are written in that case with `hbs` as `sh`; the legacy code is the ISO 639-2 code, else the macrolanguage's (`yue` gives `chi`, `zho` in MP4), else `und`. Tests: `test_chapters_save_mkv` (9 tags save and read back; fails on the old source, run from a scratch copy) and `test_chapters_language_codes`. Focused run of ten chapter test modules: 132 OK.
  **LT1** (D-123, #269): new `src/engine/language_tags.py` (RFC 5646 grammar, IANA registry bundled as `src/engine/language-subtag-registry.txt` File-Date 2026-11-30, `src/engine/iso-639-2.txt` from `mkvmerge --list-languages`, canonical form, legacy code own/parent/und, parts, lists), `tools/update_language_registry.py` (shape checks, difference for the commit message), licence note `third_party/iana-language-registry/NOTICE.txt` (checked: the registry is on IANA's protocols page and covered by its CC0 statement), release build prints the registry date and warns over 180 days, fuzz entry, `chapters.valid_language`, `iso_639_2` and `remux_helper.editor_language` moved onto it (the old exact-list rule and ICU check are gone). Measured against MKVToolNix 103.0 on 203 tags (`tests/test_language_tags.py`, live): canonical form agrees except deprecated `ji`/`in`; legacy code agrees except macrolanguage-only languages and `cel-gaulish` (explained in D-123). 158 focused tests OK (language, fuzz chapter parsers, chapter model/save/outputs/contract, metadata editor).
  **LT2** (D-124, #270, #269; owner Q-B1): `elng` is written on an MP4, M4A or MOV chapter track only when the tag says more than its three-letter code (`chapters.says_more`; `mdhd` gets the most compatible code, `yue` gives `zho`, `sh` gives `und`); files' own `elng` is read back; two regional variants of one language are both kept (Apple's reader measured: en-GB and en-ZA each with its own names, plus the bare `en` alias). Measured limit: a plain `en` track beside `en-US` is hidden behind the alias in Apple's reader, so it is listed. New loss kind `chapter-language-detail` (WebM keeps only the code; MP3, FLAC and Ogg names carry no language; the `en` / `en-US` case), new worker commands `--language-tags` and `--check-language`. D-121 got its 'Superseded in part by' note. Tests: `test_chapters_save_mp4` (4 new, 2 with Apple's reader), `test_chapters_model` (3 new), `test_chapter_editor_contract` (LanguageCommands), `test_chapters_into_outputs`. 173 focused tests OK.
  **LT3** (#269): the shared language picker. `LanguageTagField` and `LanguageTagPopover` in `src/apple/ChapterEditor.swift` replace the old text box with a menu of 25 languages, in the chapter names table, the bulk language sheet and Generate; `TrackLanguagePicker` in `src/apple/MacRemuxHelperApp.swift` now uses it too. One search (English or own name, or code), then script, region and variant menus (the ones the app's list knows for the language first), a readout of tag and name or the plain reason, Custom Tag…, recent tags in `UserDefaults`. The lists come once per run from `--language-tags` and each tag is checked by `--check-language`; the pure rules (`LanguageTagComposer`, `LanguageTagLists`, `LanguageCheck`) are in `src/apple/ChapterModel.swift` and tested window-less by `tests/chapter_editor_check.swift` mode `languages` against the worker's real lists. Type-check of the BuildApp source list clean; `test_chapter_editor_contract` and `test_chapter_editor_session` OK. Not tested: the window (never opened). Per-format notes under the picker are not built: the loss list already says what each output cannot keep. Guide (`### Languages and regions`), README data section and PROJECT_PLAN section written.
  **CP0** (measurements, plan section 11): official MKVToolNix 104.0 (DMG SHA-256 and signer team H4MM26UAYB verified, programs matched `third_party/mkvtoolnix/SHA256SUMS`, copied to scratch, image detached, `/Applications/MKVToolNix.app` untouched) behaves as 103.0 for languages, refusals and attachments; WebM keeps `ChapterCountry` (the WebM save check and loss item corrected, test added). Image track confirmed in MP4, M4A, MOV with Apple's reader (image id first in `chap` keeps FFprobe's main-language names); chapters without a picture make Apple repeat the previous picture (so mixing is an error in MP4-family output); ID3v2.3 with pictures, types 0 and 3, 1.5 MB, read by FFprobe and Apple, v2.4 with a picture read by neither; HEIC read whole by FFmpeg but without colour conversion, so `sips` reads picture files; no `zscale` or `libplacebo`, so HDR grabs are refused; real picture sizes 153 to 422 KB at 1280 px. `chapter_mp4.image_track` (pure picture-track writer) written for the measurement. Scratch scripts are in the session scratch folder, not committed.
  **CP1 to CP4** (D-126, D-127, D-128; #268, #267, #271): `src/engine/chapter_pictures.py` (store by digest, JPEG rules, `sips` and FFmpeg conversion, exact frame grabs, first frames), `chapter_mp4.image_track` / `plan_all` / `build_movie` (hidden picture track, named first in `chap`, old pictures zeroed, lifts the #246 refusal for matching tracks), MP3 `APIC` in `CHAP` with ID3v2.3, the own ID3 chapter reader, 2.4 to 2.3 conversion with `tag-frames` loss items and the long-name fix, loss kind `chapter-pictures`, the checks (`mixed-pictures` error with fixes, `pictures-not-kept`, `picture-not-kept`, `pictures-large`, `picture-missing`), worker commands `--chapter-picture` and `--modify-chapters` actions `first-frames` and `remove-pictures`, `--read-chapters` taking `{path, pictureFolder}`, the automatic first-frame setting in `--check-chapters` and `--save-chapters`. Issue 6 confirmed and fixed: a remux of an MP4, M4A or MOV with chapter pictures used to stop with "Track 3 changed its disposition" (FFmpeg lists the picture track as a cover picture); `probe` now leaves the hidden picture track out, the remux carries the pictures into MP4 and MOV output (`remux_helper.carry_chapter_pictures`) and the prediction of MKV output lists each one (`chapter_picture_losses`). Tests (all generated, real tools): `test_chapter_pictures_grab` (14), `_mp4` (12, Apple's reader returns the exact bytes), `_mp3` (8; the 300-byte-name test fails with the old rule, checked by switching the rule off), `_outputs` (7). A regression found on the way: the Apple test program printed the first title item of a chapter group, which made a plain track look hidden behind a regional one; fixed and corrected by D-125.
  **CP5** (the app side, #268, #269): `src/apple/ChapterPictures.swift` (picture folder per session, thumbnails, `ChapterThumbnail`, `ChapterPictureSection` with Choose Image…, Use Frame at Marker, Remove Picture, Reset to Automatic, drag and drop), the picture column and its menu switch, **Use Frame at Marker (P)** in the player and the P key, three Chapters-menu items and two right-click items, `Settings, Chapters`, fix buttons for the new checks, and the rule "which chapter gets the frame" (`ChapterDocument.pictureTarget`) tested window-less. Type-check of the BuildApp source list clean; `test_chapter_editor_contract` and `test_chapter_editor_session` OK. Never opened: human list #275. Guide (`### Chapter pictures`, Settings, shortcuts), README and PROJECT_PLAN written.

- **Chapter pictures review fixes (3 December 2026, commits `0e6a373` to `998b614`, not yet reviewed).** The Opus review of `79990b3` ran 1477 tests with 1 failure (the build copy list). Fixed, each with a test that fails on the old code (proved in a scratch copy): build list; PNG and over-2 MB pictures kept (`tests/test_chapter_pictures_kept.py`); exact grabs (`FramesOnATimelineThatDoesNotStartAtZero`); remux with cover art found by the `chap` reference; `MEEDYA_WEB_OPTIMISED` passed to the chapter helper (`WebOptimisedSetting`, `tests/test_chapter_worker_environment.py`; the first attempt did not type-check and was corrected in `fa74d74`); HDR automatic pictures predicted; MP3 agreed-loss list, main-language names, TDRC seconds (`tests/test_chapter_mp3_tag_loss.py`); smaller items (`tests/test_chapter_pictures_hardening.py`, a Swift sweep test). Full suite at `998b614`: 1499 tests OK, 3 skipped. Limit: #278 filed for the Swift frame-time clock; three Swift fixes are type-checked only.
- **Chapter pictures second re-check fixes (3 December 2026, not yet reviewed).** Two serious faults from the Opus re-check of `2fd2f67`, each with a test that fails on the old code (proved in a scratch copy of the old source): (A) audio saved as M4A dropped the chapter pictures silently; now carried (`export_audio` calls `carry_chapter_pictures`), and `audio_chapter_picture_left_out` lists them for MP3, FLAC and Ogg in the choices and in the saved report; (B) a chapter added to a PNG-pictured file was promised by the check and refused by the save; new pictures are PNG there and a chosen JPEG is made PNG (`chapter_pictures.format_plan` / `unify_formats`, used by both the check and `chapter_save.prepare`). Also: `automatic_first_frames` (B-frame MP4 with no edit list: the check predicts frames that cannot be taken exactly, the save goes ahead without automatic pictures and lists them) and the 20 MB reader limit raised to `MAX_KEPT_BYTES`. `tests/test_chapter_pictures_kept.py`'s old refusal test was changed to the new behaviour. Tests: `tests/test_chapter_pictures_audio_formats.py` (6); every `test_chapter_pictures_*` module (60), `test_audio_export`, `test_chapter_editor_session`, `test_chapter_editor_contract`, `test_chapter_mp3_tag_loss`: OK. Full suite not re-run. Limits: MP3 carrying from an MP4-family source is not built (listed as left out); #279 filed (MP3 PNG pictures not shown in the editor); Swift untouched (the editor does not yet ask for PNG grabs; the save converts instead).

- **Picture limits and conversion (3 December 2026, IL1 to IL8, D-129 to D-133, issues #280 to #286, built by Sonnet, not yet reviewed).** Plan `docs/plans/history/image-limits-and-conversion.md` (section 14 is the build record). Cover art at most 5000 and chapter pictures at most 2160 pixels on the longest side (settings only lower them); accepted pictures PNG, JPEG, SVG, AVIF, HEIC, JPEG XL, WebP; `src/apple/image_prepare.swift` (`ImagePrepare`, own process, decode-time downscale; added to `BuildApp.command` compile, sign and copy lists) and `src/engine/image_rules.py` read every picture file; `src/engine/svg_clean.py` cleans SVG; chapter pictures (`chapter_pictures.choose_image`), the embedded front cover of a package (`library_metadata.embedded_cover`, `chosen_poster`), carried covers an MP4 or MOV cannot hold (converted, listed as the cosmetic item `cover-converted`, approved first), FLAC and OGG exports keep the cover, Settings, Pictures, Remove Black Bars with a before-and-after sheet. **Measured:** a 16000 x 16000 transparent PNG needs 141 MB (2160) and 499 MB (5000) against 1250 MB for the old route; a palette or interlaced PNG is opened whole (1.07 GB), so it is limited to 64 million pixels (#285). **Not tested:** the windows (#286), macOS 13 (#283), a large JPEG XL, HDR stills. **Next:** the Opus review of IL3 (SVG, security) on its own, then of IL1, IL2, IL4 to IL7; the click-through #286.

- **Picture review fixes (3 December 2026, `ede508d`, `3931f4d`, `1e7fe35`, not yet reviewed).** Two Opus reviews of the picture work (SVG security; image rules) found: an `xml:id` use bomb (12 GB in 9 s), `use`-only work counting (mask and pattern nests), no total on embedded picture pixels (78 x 16 MP passed, 4 GB), quadratic scanners (160 KB of `url(` took 55 s), text joined by a removal and let through (`u@keyframes k{}rl(...)`), parts not refused (tref, cursor, font-face-uri, color-profile, handler, outside DOCTYPE), helper crashes on 1e38 sizes, unreadable encodings, the MKV poster regression, queue-inspect without picture settings, an unreadable carried cover stopping FLAC and OGG exports, M4A with a GIF cover failing with an FFmpeg error, and small items. All fixed except the two noted below; each new test was run against a scratch copy of the old source (these tests pass on the old code by design and only guard against regression: M4A JPEG and PNG covers unchanged, a readable cover not listed as unreadable, an MP4 poster still converted, a normal SVG still drawn, the standard DOCTYPE, ordinary keyframes, an ordinary size, and the comment-opener timing). macOS does not enforce RLIMIT_AS or RLIMIT_DATA (measured), so the memory ceiling is a watchdog (#289): the helper's own check (`phys_footprint`) can miss ImageIO and CoreSVG memory, and the launcher's resident-memory check from outside is the one that catches those. Not fixed: #287 (MP3 from an MKA whose first frame is an Info header), #288 (decision: standard DOCTYPE exception), #290. Tests under `/usr/bin/python3` 3.9.6: `test_join_speed` and `test_trim_player` rewritten for 3.9. **Results:** 307 focused tests (svg, image, cover, picture-bar, chapter-picture, container-fault, audio-export, join-speed, trim-player and guide modules) OK under `/usr/bin/python3` 3.9.6 and under Python 3.15.2. One `discover` run under `/usr/bin/python3` 3.9.6 (scratch HOME and TMPDIR, `PYTHONPATH=src`) at `979a304`: 1671 tests, OK, 3 skipped, 36 minutes (the earlier 3.9 run had 5 errors, now fixed). The newer Python full run was not repeated after these fixes (the earlier one was green). The Swift sources type-check with the BuildApp.command list; the helper compiles; no app was launched and no window clicked.

- **SVG cleaner bypass fixes (3 December 2026, one commit after `2bcb0f8`, not yet reviewed).** Small gaps from the Opus security re-check (no serious problem; CoreSVG fetched nothing in any run), each with a test in `tests/test_svg_cleaner_bypasses.py` that fails on the old source (proved in a scratch copy): `url(` search kept in step with the text (ASCII lower-casing only, U+0130); a quoted string broken by LF, CR or FF refused; the work budget reads `URL(#x)`; a style sheet naming a mask, clip path, filter, pattern or marker is refused (the simple option); only the two whole W3C SVG 1.0 and 1.1 DOCTYPE identifiers pass and a DOCTYPE never reaches the output (#288); the time limit is per thread. Memory comment and guide wording corrected: the helper's own check can miss ImageIO and CoreSVG memory, the launcher's outside check catches those. Focused tests (`test_svg_clean`, `test_svg_security_review`, `test_svg_cleaner_bypasses`, `test_image_prepare`, `test_image_review_fixes`, `test_image_rules`, `test_chapter_picture_formats`) OK under `/usr/bin/python3` 3.9.6 and `python3`; the full suite was 1671 OK, 3 skipped at `2bcb0f8` and was not re-run. Swift: comment only, parses.


---

## Note, 3 December 2026: main merged into this branch

`origin/main` (APAC refusal, PR #61, commits `463ed1c` and `9d7b683`) is merged into `feature/audio-formats` with an ordinary merge commit. The branch already carried the same refusal, so the conflicts were text-only and no code changed. The decision register has no number collisions (main's records are a subset of this branch's). The final merge of this branch into main (a PR) still needs the owner's approval.

## Added 4 December 2026: resizable sheets (D-136, #295)

Branch `feature/resizable-windows`, built by Sonnet, not yet reviewed. `src/apple/ResizableSheet.swift` holds the shared modifier `.resizableSheet(minWidth:minHeight:idealWidth:idealHeight:autosaveName:screenShare:largestDefault:)` and the sizing rules (`SheetSizing`). Used by five sheets (review fixes of 4 December: every sheet has a fixed opening size, never decided by its content; the window is capped at the screen's visible area with `contentMaxSize`, fitted again when its size or screen changes, and kept top-left on the screen; the sizes are worked out once per sheet; on a screen smaller than a sheet's minimum the content scrolls): the chapter editor (`chapterEditor`, at least 1000 x 760, opens at about 80% of the visible screen up to 2000 x 1300), its modifications sheet (`chapterBulk`, 440 x 320), the black-bar sheet (`blackBars`, 780 x 560), the trim player (`trimPlayer`, 720 x 600) and a file's options sheet (`queueFileOptions`, 560 x 680). The chapter editor's panes are split views (tree and details above, player and checks below). What stays fixed, and why, is listed in `tests/test_resizable_sheets.py` (alerts, the language-tag popover, file panels, Settings); a source test fails when a sheet is added that is neither resizable nor listed. Tested without a window: the sizing rules (`tests/sheet_size_check.swift`), the inventory, and the Swift type-check with the BuildApp.command list. **What it relies on, not verified by running:** a sheet's window takes `.resizable` in its style mask (the modifier inserts it; AppKit allows a resizable sheet), SwiftUI sizes the sheet from the frame's ideal size, and `NSWindow.didEndLiveResizeNotification` arrives for a sheet. **Human click-through (#295):** open each of the five sheets; open each of the three sheets that used to be sized by their content (black bars with a large picture such as 2160 x 1215, a file's options with many rows, bulk changes/Generate) and confirm each opens fully inside the screen, title bar visible, Close/Save reachable; drag every edge and corner small (it stops at its minimum, nothing cut off) and large (content grows); chapter editor: tree, details, player (keeps its shape, takes spare height), names table, checks and thumbnail grow, the three dividers move and stop at their minimums, the toolbar goes to icons at the smallest size; close and reopen, quit and reopen, to see the size remembered; full screen; a second display (large to small); a small or scaled screen (never taller than the screen); Stage Manager; Undo, shortcuts and saving still behave and the window cannot be closed while saving. Reset one sheet with `defaults delete com.MeedyaSuite.MeedyaMuxer sheetSize.<name>`.

## Added 4 December 2026: a bigger player (D-139, #297)

Plan: [player-and-suite-folder.md](player-and-suite-folder.md), Part A. Branch `feature/player-and-suite-folder`, built by Sonnet, not yet reviewed. WP-A1 (`7d52203`), WP-A2 to WP-A4 in one commit (they share files: `bef36f7`), WP-A5 documents. WP-A6, the Opus review, is not done. Test programs no longer write preference files (#299, `b705169`); existing leftover files were not touched and wait on the owner. Human click-through: #302.

## Added 4 December 2026: the Applications/MeedyaSuite folder (D-140, #298)

Plan: [player-and-suite-folder.md](player-and-suite-folder.md), Part B. Same branch, built by Sonnet, not yet reviewed. WP-B1 and WP-B3 (`4718028`), WP-B2 (`2b4a04a`), WP-B4 documents. WP-B5, the Opus review, is not done; the "Never" list in the plan's B.3 is its checklist. The owner confirmed the approach in chat on 4 December 2026. Not built: a move with an administrator password (#300), copying straight from the disk image (#301). Human click-through: #303.

**D-145 (4 December 2026, #301):** the DMG now has a background picture and the app installs itself from it; see [dmg-one-step-install.md](dmg-one-step-install.md) (click-through in its section 7) and the new release-notes sentence in the README's "Publishing" paragraph. Before the first release with it, look at the DMG window in the Finder.

## Added 4 December 2026: join space, output names, pixel shape, one-step install and progress (build 71 material)

Built on `fix/join-space-and-output-names`, not yet reviewed: [join-space-and-output-names.md](join-space-and-output-names.md) (#308, #188, #306), [exact-start-pixel-shape.md](exact-start-pixel-shape.md) (#309), [dmg-one-step-install.md](dmg-one-step-install.md) (#301) and progress with a time left (#310, D-146). Next: an Opus review of the branch, then the release procedure of section 7. The auto-updater (#304) was planned as build 71; whichever is released first takes that number.
