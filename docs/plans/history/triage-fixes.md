# Triage of the open fault issues (2 December 2026)

Built by the triage builder on `feature/audio-formats`, not yet reviewed. Every issue in the triage list was read against the branch. An issue whose fault is already fixed carries the label `fixed-on-branch` and a comment naming the commit and test; none was closed. Issues that need an owner decision, a design, real recordings or playback were left open with a one-line reason. Linked from [the run plan](../run-plan.md), Block E.

Fixes made in this pass, each its own commit with a test on generated files that failed before (tests in `tests/test_triage_fixes.py` and `tests/test_review_183.py`): #127 (73d37d9), #164 audio export (bc3d896), #118 (3e926be), #139 wording (de88351), #175 track titles (572e431) and no-cue joins (63086c7), #165 PCM layout (2cd8904). The #183 review fixes S1 to S4 and minors are in commits 6b7819b, b81717a, 35bc3b7, d5862f6, f36f6c6, dd5905b and 2d35f36.

Not tested: playback, Apple players, real recordings, large files. The fixed-before rows rest on the earlier comments and the tests they name; they were not re-run one by one here, only in the full suite at the end.

| Issue | Outcome | Evidence or reason |
| --- | --- | --- |
| #74 | Fixed before (label added) | items 1 to 4 done: refuse_mixed_placement, FILE_BRAND_KEYS, two-view refusal, 86646d9 |
| #77 | Fixed before (label added) | e4e0e09, tests/test_timecode.py |
| #82 | Fixed before (label added) | 6e54a7d, tests/test_hdr_p27.py |
| #83 | Fixed before (label added) | 6e54a7d, tests/test_hdr_p27.py |
| #84 | Fixed before (label added) | 77412fa |
| #85 | Fixed before (label added) | 93cca7d, tests/test_container_faults.py |
| #86 | Fixed before (label added) | 8643233, tests/test_new_inputs.py |
| #87 | Open, comment added | attachments still left out with a log line; needs the D-032 agreement step |
| #88 | Fixed before (label added) | 39d15a7, tests/test_write_back_details.py |
| #89 | Fixed before (label added) | 39d15a7, tests/test_write_back_details.py |
| #90 | Fixed before (label added) | 99014d5, c3e5154 |
| #91 | Fixed before (label added) | 59a46f2 |
| #92 | Fixed before (label added) | 99d2a22 (joins), 39d15a7 (remux) |
| #93 | Fixed before (label added) | 1e0d1e8, 467c884, tests/test_review_178.py |
| #94 | Fixed before (label added) | 754a1ee; pairing of different tracks stays #179 |
| #95 | Fixed before (label added) | d509539, 3d8ba57, 55d9191, D-087 |
| #96 | Fixed before (label added) | a25492d, tests/test_inventory.py |
| #101 | Open: needs design or measurement | first point needs a design for offering the choice |
| #103 | Open: needs design or measurement | tag forms through MKV; Apple-reader measurement |
| #105 | Open: needs design or measurement | seven small tag points, each needs a repro |
| #106 | Open: needs design or measurement | Opus pre-roll design and measurement |
| #109 | Open: needs design or measurement | named camera tags in the movie box; Apple measurement |
| #110 | Open: needs design or measurement | 3GPP location tags; Apple measurement |
| #115 | Partly built before | AC-3, E-AC-3, PCM, MP3 and DTS lined up; rest is #135 |
| #116 | Open: needs design or measurement | gap filling not built |
| #117 | Fixed before (label added) | P04c, test_a_join_made_by_ffmpeg_is_in_step_too |
| #118 | Fixed in this pass (label added) | 3e926be; PCM clips whose sound stops 4 ms early join into MOV and MP4; tests/test_triage_fixes.py |
| #120 | Open: needs design or measurement | five small points, one is Swift |
| #122 | Fixed before (label added) | design superseded by P04c (D-060); position tests replace the figures |
| #123 | Fixed before (label added) | placement check replaced in P04c; no media case run |
| #124 | Open: needs design or measurement | MKV tags from the movie box list; clear but larger |
| #126 | Open: owner decision | D-056 leaves the overlap stopping; shorten and report, or keep refusing? |
| #127 | Fixed in this pass (label added) | 73d37d9, D-090; first chapter moves to the start and the Run Log says so; tests/test_triage_fixes.py |
| #128 | Open: needs design or measurement | unverified; needs a repro |
| #132 | Open: needs design or measurement | needs a design |
| #133 | Open: needs design or measurement | FDK FFmpeg binary must be rebuilt and tested |
| #134 | Open: needs design or measurement | needs measuring |
| #135 | Open: needs design or measurement | needs AVFoundation measurement per codec |
| #137 | Open: needs design or measurement | needs measuring and a design |
| #138 | Fixed before (label added) | 7d0b167 |
| #139 | Partly fixed in this pass (no label) | de88351; Run Log names the lost sound frame; the loss itself and the join check notice remain |
| #140 | Open: needs design or measurement | MP2 naming across containers; design |
| #141 | Open: needs design or measurement | nine small points and the MinCache question |
| #143 | Open: needs design or measurement | cause not found |
| #147 | Open: owner | play a B-frame lead-in join in QuickTime Player |
| #148 | Open: needs design or measurement | seek behaviour; needs a design and a player |
| #149 | Open: needs design or measurement | needs measuring and a design |
| #150 | Fixed before (label added) | 8297180, 9e479d2 |
| #154 | Open: large (P13c) | after P13b |
| #155 | Open: large (P13b) | after P11c |
| #156 | Open: large (P13a) | after P11 |
| #157 | Open: needs design or measurement | needs a generated slow-motion file and measurement |
| #158 | Open: large | fixed only by P13c |
| #159 | Open: needs playback | VLC test |
| #160 | Fixed before (label added) | e23837e, tests/test_hidden_pictures.py |
| #161 | Open: needs design or measurement | small review points; none serious |
| #162 | Fixed before (label added) | e23837e |
| #163 | Partly fixed before (no label) | points 1, 2, 3, 5 in e23837e; 4 and 6 open |
| #164 | Partly fixed in this pass (no label) | bc3d896; M4A export of several-stretch sound refused with a reason; caption attachment and other rewrites not measured |
| #165 | Partly fixed in this pass (no label) | 2cd8904; mono and stereo PCM MOV to MP4; mkvmerge-split and H.264 TS points not reproduced |
| #167 | Partly fixed before (no label) | points 1 and 2 done; 3 never demonstrated |
| #168 | Open: needs design or measurement | seven limits, several need real recordings |
| #169 | Partly fixed before (no label) | points 1, 4, 5 in 51a00cd; 2, 3, 6 open |
| #170 | Fixed before (label added) | all eight points done (1378a8a and others) |
| #172 | Fixed before (label added) | points 1 to 3 and two minors; Apple time ceiling and profile 5 entry left |
| #173 | Fixed before (label added) | 2c0bdc4, fc4472d, 4ecfd04, 9fdccb7, tests/test_review_173.py; minors left |
| #174 | Open: needs design or measurement | a setting not yet built (D-084) |
| #175 | Partly fixed in this pass (no label) | 572e431 (MKV with track titles to MP4 or MOV) and 63086c7 (join with no subtitle cue in any section); four minors left |
| #176 | Partly fixed before (no label) | offered at inspection via #177 fixes; prediction in the join check and SEI comparison open |
| #177 | Fixed before (label added) | 5909196, 39932b4, 318db89 |
| #178 | Fixed before (label added) | 467c884, 8d285b7, 5387a22, f4d9a2c, 52da603; minors left |
| #179 | Open: owner (D-088 applied) | end or fill with silence would be settings, not built |
| #180 | Open: needs real media | one real Blu-ray playlist from the owner; .wtv not generated |
| #181 | Fixed before (label added) | tests/test_guide_text_181.py, test_sidecar_181.py, test_spliced_tags_181.py; 5.1 (side) label on the PGS route left |
| #182 | Open: needs design or measurement | features, not faults |

**Terminal line (2 December 2026):** built in `73d37d9`, `bc3d896`, `3e926be`, `de88351`, `572e431`, `63086c7`, `2cd8904` and the #183 fixes `6b7819b`, `b81717a`, `35bc3b7`, `d5862f6`, `f36f6c6`, `dd5905b`, `2d35f36`; table committed in `801dc30`. Superseded for the later review (R14) by the comments on #185 and #186. History: the outcomes now live on the issues; this table is no longer kept up to date.
