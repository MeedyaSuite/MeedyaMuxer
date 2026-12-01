# Run plan: known faults, exact joins and the format work (D-048)

Status, 1 December 2026: the order of work for the autonomous run that D-048 describes. Written on Opus for builders on Sonnet or Haiku. Nothing below is built unless the package says so. P04 was redesigned after it was built (exact-starts E16); its rework, P04b, is built with open points (#122, #123). The designs live in [exact-starts.md](exact-starts.md) and [metadata-and-formats.md](metadata-and-formats.md); this file only orders and scopes the work. When the run ends, give this file one terminal line and move it to the history folder.

Starting point: branch `feature/audio-formats`, HEAD `59a46f2`, 233 tests. Package P01 is being built, partly committed and partly in the working tree. Already built but not yet used by joins: `src/exact_starts.py` and `plan_exact_start` (exact-starts step 1), `src/mp4_edits.py` (step 2) and `src/lossless.py` (step 4).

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

---

## 2. Settled from the owner's principles (no question needed)

These were settled by applying recorded decisions and the owner's standing principles. They are listed so that they can be checked, not asked.

1. **Sound at join points in MP4 and MOV** (#45, exact-starts 4.10, redesigned after P04 with E16). Every MP4 or MOV join whose sound is AAC gets one edit per section, after the sound's true sample durations are restored. Each later section's sound edit starts on a whole sound packet at or before its first picture, and no sound track has an empty edit inside it.
   - Apple's frameworks and FFmpeg reading by timestamps then keep the sound in step to within 0.05 ms, whole and trimmed, H.264 and HEVC, 48 and 44.1 kHz, AAC from FFmpeg or Apple (E16 f).
   - Between trimmed sections, the next section's sound may start up to one sound frame (about 23 ms) before its first picture. That is what lets every player start it on a whole frame; sync is unchanged. Settled from the principles (sensible, nothing lost): the alternative leaves FFmpeg-based players up to 21 ms early in every later trimmed section.
   - Something that plays the sound as one continuous run still drifts by up to one sound frame per join point, about as without edits. That cannot be fixed without re-encoding sound, so the join check says so (notice J) and points to MKV.
   - Settled by "never lose": nothing is cut or re-encoded. It is also settled by D-038: this is the best supported method, exact in Apple's players and no worse than today elsewhere.
2. **When the edits cannot be written** (sound other than AAC, a gap in a clip's sound that its neighbours' own sound cannot cover, text tracks until P05, or a failed check), the plain export is published only when its drift, read from its own tables, is under half a frame. Then notice H is shown. Otherwise the join stops and suggests MKV (notice I). Settled by "never publish a wrong file": FFmpeg plays the opening of the file inside an empty edit (E16 c), so a gap is never written as one.
3. **HEVC setup data added for MKVToolNix is removed again at the MP4 or MOV export**, when no source carried any of its own. The SEI messages copied from the setup data go too, when no source packet carries SEI of its own (#112). The output then holds the sources' own packets. Apple decodes both forms (E14 e, E16 i). Setup data that a source carried itself is always kept (D-044); where a source also carries its own SEI, the copied SEI stays and the log says why (keep both).
4. **TrueHD cuts (#42)** start each TrueHD track at its first major sync packet at or after the cut. The section's sound starts up to 16 access units (about 13 ms at 48 kHz) after its first picture, as silence, with sync kept by timestamps. Settled by "never lose sync, change nothing unsure": nothing is decoded or invented.
5. **Opus cuts** keep today's rule. The log names the possible late start, and an issue is filed for pre-roll handling. Only AAC was tested (4.10.3).
6. **D-049 settings**: the three choices go under Settings → Remuxing as "When a recording changes picture shape (MKV)", with Longest-running part as the default (D-049). The same choice is offered for each file and each join when shapes differ.
7. **CodeQL is not used.** Its licence allows only open-source codebases, or a GitHub Advanced Security licence. This repository is private with no licence, and the organisation is on GitHub Free. Other scanners are used instead (section 5).
8. **The release goes to the main checkout's `build/release/`.** The files already there are moved, never deleted, into a subfolder named after their version and build ID before the new ones are copied in (P41).
9. **Method for each exact start in MP4 and MOV** (D-050, exact-starts 4.11). Automatic prefers lossless re-compression for HEVC where it can be used and the run is within the limits (250 pictures, 2 GB); otherwise a hidden lead-in; otherwise a keyframe start. MKV keeps D-047.
    - **Why:** D-038 asks for the best supported method. E15 measured re-compression in one `hvc1` sample description exact in AVFoundation, FFmpeg (software and VideoToolbox) and VLC 3, where a lead-in is exact only in Apple's players.
    - **The user can change it:** a setting in Settings → Joining with a safe default (Automatic), and a per-section choice in the trim player, the same pattern as D-049.
    - The limits are named constants that can be changed later without a new decision.
10. **Not in this run** (D-048 covers faults, exact joins and the format plan; these are neither). They stay open with their reasons:
   - #67 join speed, an enhancement. P07's window reads and P13's space estimate help it, but the rest stays open.
   - Research or owner questions: #2, #30, #31, #35, #39, #47.
   - Enhancements not started: #15, #21, #26, #52, #53.
   - Enhancements partly built: #11, #58, #60, #62 and #63, except the faults in them that a package names.
   - Issues "on main (checks open)", which wait for a person to try them or for a review, not for code.

## 3. Questions for the owner

**None.** Nothing in this run needs a new answer. These are already waiting on the owner and are not asked again:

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
- **Files:** `src/remux_helper.py`, `src/library_metadata.py`, `src/recording_details.py`, `tests/test_container_faults.py`.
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
- **Files:** `src/remux_helper.py`:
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
- **Files:** `src/mp4_edits.py`; `src/remux_helper.py` (the export stage in `run_join_job`, `remux(..., apple_hevc=True)` setup-data removal, section facts from `verify_join_packets`, notices H, I and J); `src/MacRemuxHelperApp.swift`, only if the join check needs a field to show notice J; `tests/test_mp4_edits.py`, `tests/test_joining.py`.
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
- **Files:** `src/mp4_edits.py` (the planner, checks 3a and 3b, `plain_export_drift`); `src/remux_helper.py` (`plan_clip_trim`, `plan_exact_start`, `sound_between` and `keep_priming_packet` callers with the new `quicktime` argument and packet counts; `trim_join_clip`; `verify_join_packets` and `section_facts` for `cut` and the last-packet allowance; `add_inband_setup` with `-copyts`; `stage_for_append` and `remux(..., remove_added_setup=…)` for the SEI rule and `sei_packet_count`; `line_up_join_sound` for which joins get edits, level 3 and the notices; `report_lost_cut_sound` and `unedited_drift` removed or narrowed); `src/MacRemuxHelperApp.swift` only for notice J's new words if they live there; `tests/test_mp4_edits.py`, `tests/test_joining.py`, `tests/media_fixtures.py` (the Apple-AAC, MKV, short-sound and AC-3 variants); `docs/USER_GUIDE.md` (the "Sound at join points" paragraph).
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
- **Files:** `src/mp4_edits.py`, tests.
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

**R2: Opus review of P02 to P05, P04b included.** It includes re-running the E14 measurements on the built code. When it is clean, close #45 if every case passes, and comment on #92 and #73.

### Block C: exact starts in MP4 and MOV (exact-starts steps 1 and 3)

Under D-050, lead-ins come first here because they need no encoder and work for H.264. Block D then adds re-compression for MKV and, in P11b, for MP4 and MOV. From P11b on, Automatic prefers re-compression for HEVC in MP4 and MOV.

**P06: rest of step 1, and the corrected guard**
- **Issues:** #65.
- **Files:** `src/remux_helper.py`, `src/exact_starts.py`, `tests/test_exact_starts.py`, `tests/test_joining.py`.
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
- **Issues:** #65.
- **Files:** `src/remux_helper.py`, tests.
- **Do:** exact-starts 4.4, levels 1 and 2, with the staging and setup-data stage included (4.10.4).
- **Accept:** an injected failure at append, at verification and at setup data each end in attempt 2 with notice E; `Cancelled` is never caught; the attempt folders are new each time.
- **Risk:** high (restructures the join).
- **Review:** yes, R3.
- **After:** P06.
- **Ships alone:** yes. It is inactive until a section is re-compressed and tested by monkeypatching.

**P08: lead-ins switched on for MP4 and MOV**
- **Issues:** #65, #42 (from the lead-in design only).
- **Files:** `src/remux_helper.py`, `src/mp4_edits.py`, tests.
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
- **After:** P05, P07.
- **Ships alone:** with P09, which supplies the texts.

**P09: trim player, join check and guide for exact starts**
- **Issues:** #65, #66.
- **Files:** `src/TrimPlayer.swift`, `src/MacRemuxHelperApp.swift`, `docs/USER_GUIDE.md` (new topic "Starting a section on any frame", and "Sound at join points" under Joining), `tests/test_user_guide.py`.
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

### Block D: exact starts in MKV (exact-starts steps 5, 7 and 8)

**P10: assembling and checking a re-compressed section (functions only)**
- **Issues:** #65.
- **Files:** new `src/exact_sections.py`, so that `remux_helper.py` does not grow; tests.
- **Do:** exact-starts 4.3.4 and 4.3.7, using the built `src/lossless.py`. Not wired into joins.
- **Accept:** on the HEVC 8-bit and 10-bit fixtures (exact-starts section 5, test 3, first half), every picture is identical, the tail keyframe is placed correctly, and orientation is kept.
- **Risk:** high.
- **Review:** yes, R4.
- **After:** R3.
- **Ships alone:** yes (unused).

**P11: re-compression switched on for MKV**
- **Issues:** #65.
- **Files:** `src/remux_helper.py`, `src/exact_sections.py`, tests.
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
- **Issues:** #65, #72 (Apple decoding check); D-050.
- **Files:**
  - `src/exact_starts.py`: the 4.11 rules, limits and the `method` override per section;
  - `src/remux_helper.py`: the chain re-compression, then lead-in, then keyframe start in fallback levels 1 and 2; no setup-data removal when a run exists; completeness cleared;
  - `BuildApp.command` and a new `src/apple_decode_check.swift`, the bundled helper made from P02's tool;
  - tests.
- **Do:** exact-starts 4.11, the "How re-compression is built" and "Run-time checks" parts, and its tests.
- **Accept:**
  - 4.11 tests, HEVC 8-bit and 10-bit, MP4 and MOV;
  - every picture identical in FFmpeg software, VideoToolbox forced and the bundled Apple check;
  - each fallback step taken under an injected failure.
- **Risk:** high.
- **Review:** yes, R4.
- **After:** P11.
- **Ships alone:** with P11c.

**P11c: settings and per-section choice of method**
- **Issues:** #65; D-050.
- **Files:** `src/MacRemuxHelperApp.swift` (Settings → Joining, the two settings), `src/TrimPlayer.swift` (the Start method menu and the per-method texts of 4.11), the job JSON (`trims[i].method`), `docs/USER_GUIDE.md` (the methods, player notes and settings), tests.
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
- **Files:** `src/lossless.py`, `src/exact_sections.py`, tests.
- **Do:** exact-starts 4.3.3 (step 7) and the refusal of enhancement layers. The fixtures follow 9.6.
- **Accept:** exact-starts section 5, test 5, checked independently with `dovi_tool` and `hdr10plus_tool`.
- **Risk:** moderate to high.
- **Review:** yes, R4.
- **After:** P11.
- **Ships alone:** yes.

**P13: space, progress, stop, records** (Haiku or Sonnet)
- **Issues:** #65, #45.
- **Files:** `src/remux_helper.py`, `docs/decisions/` (a new record "Exact-start method for each output", applied from D-038 and D-040; a new record "Sound at join points", applied from D-038 and D-044 with the items of section 2 points 1 to 3), `docs/decisions/README.md`, `docs/PROJECT_PLAN.md`.
- **Do:** exact-starts 4.7 (with the 2a additions), 4.8 and 4.9.
- **Accept:** a space test, a stop test, the decision-register check, and a comment on #65.
- **Risk:** low.
- **Review:** light, in R4.
- **After:** P12.
- **Ships alone:** yes.

**R4: Opus review of P10 to P13, including P11b and P11c.** #65 stays open after it for the owner's manual acceptance (exact-starts step 9).

### Block E: other known faults

**DS1: Opus diagnosis sessions** (read-only; they may run alongside Block B or C). The answers are written into this file as short designs, committed between packages.
- **(a) #48:** carrying or converting `mov_text` in joins. Decide whether it is carried or converted, and what styling survives each way (D-044).
- **(b) #72 item 1:** a trimmed open-GOP HEVC section shows one picture early in FFmpeg-based players.
- **(c) #74 items 3 and 4:** Dolby Vision joins into MOV, and RPU clips failing the joined-MKV check; MV-HEVC spatial and spherical joins into MOV or MP4.

**P14: TrueHD cuts**
- **Issues:** #42.
- **Files:** `src/remux_helper.py` (`plan_clip_trim`, `sound_between`), tests.
- **Do:** section 2 point 4 of this plan. Check first that FFprobe marks TrueHD major sync packets as keyframes; if not, read the major sync signature (`0xF8726FBA`) from the packet data. Test fixtures come from `ffmpeg -c:a truehd -strict -2`.
- **Accept:** trimmed TrueHD sections join into MKV, and the sound is placed by timestamps within 1 ms.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.

**P15: MP4 and MOV chapters in Joining**
- **Issues:** #43.
- **Files:** `src/remux_helper.py` (`read_join_inputs`, the 4.10.4 staging with `-map_chapters 0`), tests.
- **Do:** treat the QuickTime chapter text track as chapters, not as a track to pair, and carry them by the existing chapter logic.
- **Accept:** MP4 and MOV clips with chapters join into MKV, MP4 and MOV with their chapters.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.

**P16: `mov_text` in joins**
- **Issues:** #48.
- **Files:** `src/remux_helper.py`, tests.
- **Do:** the design from DS1 (a).
- **Accept:** the design's tests.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** DS1 (a), P05.
- **Ships alone:** yes.

**P17: write lost details back** (metadata E.1 step 4)
- **Issues:** #89 F15, #49, #92 F18 (plain MKV-to-MP4 remux), #88 F14, and #59's note that M4A from video loses file metadata.
- **Files:** `src/remux_helper.py`, `src/library_metadata.py` (the `elng` box writer), `src/audio_export.py`, tests.
- **Do:** metadata-and-formats B.8 rows for regional languages, AAC start padding and M4A tags. F18 reuses P04's code for true durations and the AAC edit (as reworked in P04b: the first edit is placed to the sample, which FFmpeg also honours).
- **Accept:** `mkvmerge -J` shows `language_ietf`; `elng` is present with packet hashes unchanged; decoded audio is identical to the original (hash and sample count as B.8); the M4A tags read back.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** P04b.
- **Ships alone:** yes.

**P18: APAC copy details**
- **Issues:** #59, #62.
- **Files:** `src/AppleAudioCopy.swift`, `src/remux_helper.py`, tests.
- **Do:** verify that the Apple copy keeps languages and chapters, write them back where it does not (D-046), and report what cannot be written (D-032).
- **Accept:** generated APAC file (AVAssetWriter, as in #59): language and chapters read back after an M4A, MOV and MP4 copy.
- **Risk:** moderate.
- **Review:** yes, R5.
- **After:** R2.
- **Ships alone:** yes.

**P19: lesser findings, Python** (#72 items 2 to 6, #74 items 1 and 2)
- **Issues:** #72, #74.
- **Files:** `src/remux_helper.py`, `src/recording_details.py`, `src/library_metadata.py`, tests.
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

**P20: open-GOP lead-in picture, and Dolby Vision joins**
- **Issues:** #72 item 1, #74 item 4, then the Dolby Vision row of exact-starts section 2.
- **Files:** as DS1 (b) and (c) say.
- **Do:** the DS1 designs. When Dolby Vision joins pass, remove notice F from `exact_starts.choose_start_method` and run the Dolby Vision fixture end to end (exact-starts step 7).
- **Accept:** the designs' tests and exact-starts section 5, test 5, with Dolby Vision switched on.
- **Risk:** high.
- **Review:** yes, R5.
- **After:** DS1 (b) and (c), P12.
- **Ships alone:** yes.

**P21: MV-HEVC spatial and spherical joins into MOV and MP4**
- **Issues:** #74 item 3, #60.
- **Files:** as DS1 (c) says.
- **Do:** the DS1 (c) design. If the design says it needs real recordings, build only what the generated fixtures can prove and say so on #60.
- **Accept:** the design's tests.
- **Risk:** high.
- **Review:** yes, R5.
- **After:** DS1 (c), R2.
- **Ships alone:** yes.

**P22: trim player and saving**
- **Issues:** #64, #68.
- **Files:** `src/TrimPlayer.swift`, `src/MacRemuxHelperApp.swift`, `src/library_metadata.py` (`publish_file`), tests.
- **Do:**
  - end the file scan's process when the player closes;
  - keep keyboard shortcuts working after typing a time (move focus back on submit);
  - read free space on a timer or when the folder changes, not on every redraw;
  - with packets that have no duration, use the frame duration so that the player and the join agree;
  - on drives without hard links, reserve the name with a hidden temporary file in the same folder, so that a kill leaves no empty file under the real name.
- **Accept:** the build passes; Swift fixtures for the scan ending and the shortcut focus; a Python test simulating a kill between reserving the name and moving the file in.
- **Risk:** low to moderate.
- **Review:** yes, R5.
- **After:** P09.
- **Ships alone:** yes.

**P23: regression tests and colour range** (Haiku or Sonnet)
- **Issues:** #17, #32, #36, #46.
- **Files:** `src/remux_helper.py` (`verify_metadata`, colour range), tests.
- **Do:**
  - add media regression tests for #32 (priming and chapters), #36 (long clip first) and #46 (commentary to MOV);
  - for #17, treat an unspecified colour range as equal to the MP4 muxer's default.
- **Accept:** the #17 fixture from the issue remuxes to MP4; the three regression tests fail on the parent of each fix and pass now.
- **Risk:** low.
- **Review:** light, in R5.
- **After:** R2.
- **Ships alone:** yes.

**R5: Opus review of P14 to P23**, in two sittings if large.

### Block F: the metadata and format plan (metadata-and-formats E.1 steps 1 and 4 to 14)

**P24: inventory check for remux and plain copy**
- **Issues:** #96 F22, #70, #3.
- **Files:** new `src/inventory.py`, `src/plain_copy.py`, `src/remux_helper.py`, tests.
- **Do:** E.1 step 1 for plain copy and remux; the SEI-only and parameter-set-only digests (B.8 last row). Unexplained differences become D-032 notices.
- **Accept:** each known loss in B.2 and B.3 is reported, not passed.
- **Risk:** high (central check).
- **Review:** yes, R6.
- **After:** R5.
- **Ships alone:** yes.

**P25: inventory check for joins and audio outputs**
- **Issues:** #70.
- **Files:** `src/inventory.py`, `src/remux_helper.py`, `src/audio_export.py`, tests.
- **Do:** E.1 step 1 for the remaining paths.
- **Accept:** B.4 and B.5 losses are reported.
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P24.
- **Ships alone:** yes.

**P26: timecode**
- **Issues:** #77 F3.
- **Do:** E.1 step 5.
- **Accept:** `rich.mov` to all three outputs and back (the fixture recipe is in the research folder named by metadata-and-formats; regenerate it if that folder is gone).
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P25.
- **Ships alone:** yes.

**P27: HDR10 metadata from the stream, and staging precision**
- **Issues:** #83 F9, #82 F8.
- **Do:** E.1 step 6.
- **Accept:** as E.1 step 6.
- **Risk:** high.
- **Review:** yes, R6.
- **After:** P25.
- **Ships alone:** yes.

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

**P29: TS and PS plain copy, part 2**
- **Issues:** #71.
- **Do:** E.1 step 7, second half: reformat Blu-ray and DVD LPCM with a decoded-sample check; send TS and M2TS files with PGS through the full workflow.
- **Accept:** `disc.m2ts` to all three outputs, with decoded samples identical.
- **Risk:** moderate.
- **Review:** yes, R6.
- **After:** P28.
- **Ships alone:** yes.

**R6: Opus review of P24 to P29.**

**P30: TS splices and programme-table changes**
- **Issues:** #94 F20, #71.
- **Do:** E.1 step 8 and C.1. Joining the parts uses Block B's join, so it gets the 4.10 fixes.
- **Accept:** `splice.ts`, `hsplice.ts`, `pmtchange.ts`: every packet present once, sync within each part, durations that add up.
- **Risk:** high.
- **Review:** yes, R7.
- **After:** R6.
- **Ships alone:** yes.

**P31: several programmes**
- **Issues:** #93 F19.
- **Files:** worker and a chooser in the Remuxing options sheet (Swift).
- **Do:** E.1 step 9: one output per programme by default, and the user may pick.
- **Accept:** `multi.ts`.
- **Risk:** moderate.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** yes.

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

**P33: picture-shape setting and chooser (D-049)**
- **Issues:** #70, #71; D-049.
- **Files:** `src/MacRemuxHelperApp.swift`, `docs/USER_GUIDE.md`.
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

**P34: broadcast guide details as tags**
- **Issues:** #71, #70; D-046.
- **Do:** E.1 step 11 (SDT, EIT, TDT and TOT to title, description, genre, channel and broadcast date; never overwrite a title). The unit tests use synthetic sections.
- **Accept:** as E.1 step 11.
- **Risk:** moderate.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** yes.

**P35: sidecar for data the output cannot hold**
- **Issues:** #87 F13.
- **Do:** E.1 step 12, with consent (D-032).
- **Accept:** the sidecar's packet hashes equal the source PIDs.
- **Risk:** moderate.
- **Review:** yes, R7.
- **After:** P30.
- **Ships alone:** yes.

**R7: Opus review of P30 to P35.**

**P36: new input types**
- **Issues:** #71.
- **Files:** `src/plain_copy.py`, `src/remux_helper.py`, the Swift file filters, `docs/USER_GUIDE.md`.
- **Do:** metadata-and-formats D:
  - `.m2t .tp .trp .evo .evob .mod .tod .vro .wtv .f4v .divx .dv .nut .ivf .obu .av1 .w64 .rf64 .bwf`;
  - then `.mpls` through mkvmerge.
- **Accept:** the generated files of D, each to the outputs D lists as working.
- **Risk:** moderate.
- **Review:** yes, R8.
- **After:** R7.
- **Ships alone:** yes.

**P37: TV recordings in Joining, Metadata and the trim player**
- **Issues:** #71; D-045, D-048.
- **Do:** E.1 step 13, second half. Stage each TS-family clip to MKV before cutting or appending.
- **Accept:** `a43.ts` + `a43.ts` joined to all three outputs; a trimmed TS section; Metadata reads a TS file; the trim player opens one (Swift fixture).
- **Risk:** moderate to high.
- **Review:** yes, R8.
- **After:** P36.
- **Ships alone:** yes.

**P38: joining across picture shapes (MP4 and MOV only), and one remaining fault**
- **State (1 December 2026):** only F7 (#81) is built, brought forward to complete P05 (D-056), not reviewed. The rest is not started.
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

**P40: security and code-validity scans, with fixes until clean.** Section 5. Opus triages the findings, Sonnet fixes them, and only the fixed checks are re-run, for at most three rounds.

**R9: final Opus review** of the whole run (`2d8c902..HEAD`), with the full tests and a normal build. It looks at joins end to end, everything that writes or replaces files on disk, and every subprocess call that takes a user's path.

**P41: release build.** Section 7.

---

## 5. Security and code-validity scans (P40)

**Already installed, used as they are:**

| Tool | Version | Run on |
|---|---|---|
| gitleaks | 8.30.1 | `gitleaks git --redact -v .` (whole history), then `gitleaks dir --redact .` (working tree, which takes in the untracked files) |
| ShellCheck | | `shellcheck -s bash -S warning BuildApp.command Launch.command src/build_fdk_ffmpeg.zsh` as advice, because all three are zsh scripts, which ShellCheck refuses by default. Also `zsh -n` on each, which must pass. |
| SwiftLint | 0.65.1 | `swiftlint lint --strict` is too noisy at first, so run `swiftlint lint --reporter json src` and fix every error-level finding. Fix warning-level correctness findings: `force_cast`, `force_try`, `force_unwrapping` where a crash is possible on user data, and the `unused_*` rules. Style warnings become one issue. |

**Needs no installation:**

- `clang --analyze -Xanalyzer -analyzer-output=text src/compact_flac.c src/pgs_images.c` (Xcode);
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
2. **Version:** 0.20.0 (D-004: new functionality raises the minor version), with `CFBundleVersion` the next build number after 64. Set both in `BuildApp.command` and commit "release candidate v0.20.0 build N (no tag)".
3. **Build** in this worktree, by the README section "Build and publish a GitHub release":
   - MediaInfo is reused from `build/MeedyaMuxer.app`, or `MEEDYA_MEDIAINFO_BUILD` is set;
   - `dovi_tool`, `hdr10plus_tool` and `librsvg` must be present;
   - run `./BuildApp.command --release`. This writes `build/release/MeedyaMuxer.app` and `build/release/MeedyaMuxer-macOS-arm64.zip` **in this worktree**.
4. **Checks** (README, "Before publication"):
   - extract the ZIP into a new temporary folder;
   - `codesign --verify --deep --strict`, and the version and build ID with PlistBuddy;
   - confirm that the FDK encoder is not in the archive;
   - run `--setup-tools` and the README smoke test (two generated clips joined into MP4) from the extracted app;
   - record the signing identity, and record that the build is not notarised.
5. **Into the main checkout's `build/release/`** (`../MacRemuxHelper/build/release/`, git-ignored):
   - list what is there, with size, SHA-256, and the app's version and build ID. On 1 December it held `MeedyaMuxer-macOS-arm64.zip` (26 November) and `MeedyaMuxer.app` (1 December 00:34);
   - make a new folder `previous-<version>-<build ID>/` for each set and move them in with `mv -n`, stopping if a target already exists;
   - copy the new app and ZIP in with `ditto`, into names that do not exist yet;
   - record their SHA-256 values in HANDOFF.

   Nothing is deleted or overwritten.
6. **No tag, upload, pull request or merge.** HANDOFF names the release candidate, its checks and what waits on the owner.

---

## 8. The next packages to hand out

P01 is being built. Next, in order:

1. **R1**, the Opus review of P01. It is read-only and can start as soon as P01's last commit is pushed.
2. **P02**: fixtures and the Apple check (Haiku or Sonnet).
3. **P03**: 2a-i (Sonnet, then R2 later).

After those come P01-fix (if R1 finds anything serious), then P04b (the rework of P04 after E16) and P05. The Opus diagnosis sessions DS1 (a) to (c) can run alongside.

## Added after the plan was written (1 December 2026)

These join the queue; the orchestrating session orders them.

- **A1 · Auro-3D detection (D-051, #38).** Decode a few seconds of each lossless candidate track (TrueHD, DTS-HD MA, FLAC, ALAC, 24-bit PCM) with FFmpeg to 24-bit samples and look for the Auro-Codec block pattern in the low bits, accepting a block only when its checksum matches. Source of the method: the MIT-licensed detector at github.com/cinema-ONE/auro3d-detector (read its LICENSE and that of its upstream before reusing code; credit it). Only 24-bit, unaltered samples can carry it. Run it where conversion could be offered (join check and remux inspection), show which track was detected ("Auro-3D detected: track 2"), remove the tick box, add a right-click "Treat as Auro-3D" that lists the clip's lossless audio tracks to choose from (D-052). The job and join-check messages carry the choice as a list of track numbers per clip, replacing the one yes/no per clip (`auro`, `mark_auro_tracks`), and only the named tracks are protected. Name-based detection stays. Any detection error means "not checked", shown as such, never "not Auro-3D" silently. No Auro-3D sample is available here, so positive detection is unverified until the owner supplies one: say so in the guide and the issue. Opus review required.
- **A2 · Ordinary tags refused on MP4 remux (#100).** Serious; ahead of the join packages.
- **A3 · Keep the replaced front cover (applied from D-044 and the keep-both principle).** When a supplied poster becomes the front picture in an MP4, MOV or MKV package, the old front picture stays as a further picture with its name and description.
