# P40 security and code-validity scan report

**Closed:** point-in-time report of 2 December 2026; live checks are in `docs/security-automation.md`.

Run on 2 December 2026 on branch `feature/audio-formats` (start `9c38626`). Nothing was uploaded: every tool ran locally with telemetry off
(`SEMGREP_SEND_METRICS=off`, `--metrics=off`, `--disable-version-check`, no login, no registry or `--config auto`). Python tools were installed
only into `Build Infrastructure/Cache/Python/security-scanners` (a `uv venv`); nothing global, nothing in the project. Scratch files were
kept in the session's scratch folder, with `HOME` and `TMPDIR` pointed there. No app was launched and no media of the owner's was used.

## Tools and counts

| Tool | Version | Command (short) | Before | After |
|---|---|---|---|---|
| Ruff | 0.17.6 | `ruff check --no-cache --isolated --select F,E9,B,S src tools tests` | 580 | 46 with `ruff.toml`; 555 with no config (the difference is the listed policy rules) |
| Ruff, extra rules | 0.17.6 | `--select PL` (pylint style) | 959 | not acted on (style) |
| Bandit | 1.9.4 | `bandit -r src tools` | 2 High, 8 Medium, 94 Low | 0 High, 0 Medium, 85 Low |
| Semgrep CE | 1.187.0 | `semgrep scan --config <rules>/python --config <rules>/bash --config <rules>/c` (rules: a local clone of `semgrep/semgrep-rules`, commit `a5ad1714f00c`) | 43 (3 files timed out), then 79 with no timeout | 79 (all triaged, see below) |
| gitleaks | 8.30.1 | `gitleaks git --redact -v .` (305 commits) and `gitleaks dir --redact .` | no leaks | no leaks |
| ShellCheck | 0.11.0 | `shellcheck -s bash -S warning BuildApp.command Launch.command src/apple/build_fdk_ffmpeg.zsh`, and `zsh -n` on each | clean, `zsh -n` passes | unchanged |
| SwiftLint | 0.65.1 | `swiftlint lint --reporter json src tools tests/*.swift` | 193 (53 serious) | unchanged (style, see below) |
| swiftc | Xcode's | `swiftc -typecheck` with the `BuildApp.command` flags on the five app programs, `pgs_ocr.swift`, `shapecheck.swift` | no warnings or errors | unchanged |
| clang analyzer | Xcode's | `clang --analyze -I/opt/homebrew/include src/engine/compact_flac.c src/engine/pgs_images.c` | nothing | nothing |
| compile | Python 3.14 | `python3 -X dev -W error -m compileall -q -f src tests` | passes | passes |

Semgrep needed `--timeout 0 --max-target-bytes 0`: the three largest files (`remux_helper.py`, `library_metadata.py`, `mp4_edits.py`) timed out under the defaults, so the first
run silently skipped them. The 79 results were all reviewed.

## Real findings, fixed (each its own commit, none yet reviewed)

| # | Finding | Tool | Fix | Commit |
|---|---|---|---|---|
| 1 | Tags and chapters that MKVToolNix writes out of a file were parsed with the standard XML reader, which accepts a document that declares nested entities (the "billion laughs" expansion). Five places. | Bandit B314, Ruff S314, Semgrep use-defused-xml | New `src/engine/safe_xml.py` refuses entity declarations (MKVToolNix's own harmless `<!DOCTYPE ... SYSTEM "matroskatags.dtd">` line is still accepted); used at all five places; added to the `BuildApp.command` copy list. Tests: `tests/test_security_scan.py` (5). | `5d8a7c2` |
| 2 | In `flac_removal.py`, two `assert` statements carried the calls into the native helper (`lib.ranges`, `lib.copy_filtered`). Python drops asserts under `-O`, which would skip the work and leave a damaged file. Seven more asserts were checks on untrusted file data. | Ruff S101 | All nine are now `require(...)` checks that stop with a plain message. Tried end to end on a generated MP4 with AAC and FLAC tracks (FLAC removed, file decodes). Tests: no `assert` left in the file, and `require`. | `a2f475f` |
| 3 | `catalog_json` sends the user's key or session token, and `urllib` keeps the `Authorization` header on a redirect, so a redirect to another host or to plain HTTP would carry the token. | Bandit B310 (reasoned further by hand) | `StayOnServer` redirect handler refuses redirects to another host or to non-HTTPS; a non-HTTPS root is refused before anything is sent. Tests (4). | `6c95902` |

## Suppressions added (all narrow, all commented in the code)

| Where | Rule | Why |
|---|---|---|
| `src/engine/library_metadata.py` three `urlopen` calls and the request line | Ruff S310, Bandit B310 | The scheme and host were checked just above each one (HTTPS only; `tv.apple.com`; `image.tmdb.org` or `*.mzstatic.com`, port 443, no credentials). |
| `src/engine/safe_xml.py` | S314, B314 | `_check()` has just refused entity declarations, which is the unsafe part. |
| `src/engine/remux_helper.py:3974` | S105, B105 | `token` is a subtitle markup tag such as `</font>`, not a password. |
| `src/engine/library_metadata.py`, `src/engine/inventory.py` | S324, B324 | Not a suppression: `hashlib.md5(..., usedforsecurity=False)`. The MD5 is a field in the VSMeta format and the MD5 of an empty string, not a security use. |
| `ruff.toml` (project-wide, each with the reason in the file) | S603, S607 | Every subprocess call uses an argument list, never a shell (no `shell=True` anywhere; `os.system`, `eval`, `exec`, `pickle`, `extractall`, `mktemp` and `yaml.load` are not used). |
| `ruff.toml` | B905 | `zip(strict=)` needs Python 3.10; the app runs on the system 3.9. Style. |
| `ruff.toml` | B023 (34 sites) | Checked one by one: each inner function is called inside the loop that defines it and never kept for later. |
| `ruff.toml` | B020 (9 sites) | `for ... in ebml_children(file, end)`: the iterable is evaluated once, before `end` is rebound. |
| `ruff.toml`, tests only | S101, S311 | Tests use `assert` and random fixtures. |

## Semgrep results (79), triaged

- 62 `dangerous-subprocess-use-audit`: an audit rule that flags every non-literal subprocess argument. All use argument lists with no shell. User paths are made absolute first (`Path(...).absolute()` / `.resolve()`), so a name starting with `-` cannot be read as an option. Not a fault; not annotated one by one.
- 5 `use-defused-xml` (imports of `xml.etree`): reading is now done through `safe_xml` (finding 1); the imports remain for building XML. Not a fault.
- 5 `string-concat-in-list`: deliberate adjacent string literals inside a call. False positive.
- 2 `arbitrary-sleep` (`job_control.py:100`, `media_analysis.py:70`): short polling loops. Style.
- 2 `return-not-in-function`, 1 `useless-inner-function` (`finish` in the join, defined before `attempt(...)` is called): parser false positives.
- 2 `dynamic-urllib-use-detected`: checked, see suppressions.

## Manual security read (what was looked at)

- Subprocess calls: argument lists only; user paths absolute.
- Temporary files: all use `tempfile.TemporaryDirectory`, `TemporaryFile` or `mkstemp`; none use `mktemp` or `/tmp` by name.
- Job JSON (`--job`, `--join`): written by the app itself and passed as one argument; a missing field raises and is reported through the run log. Not an outside input, so not hardened further.
- Catalog keys: the TheTVDB key goes in the login body, the session token and TMDB token in a header; no key is written to the log. IDs put into URL paths are checked to be ASCII digits first.
- Homebrew installer: downloads the official installer over HTTPS only after the user agrees in a dialog. This is the standard method and is a decision for the owner, not a fault.
- Archive extraction: none (no `tarfile`, `zipfile` or `extractall`).
- Bundled MKVToolNix 104.0 (GPL-2.0-or-later, notice and `COPYING` in `third_party/mkvtoolnix`): the build checks the files against `SHA256SUMS` before bundling. Auro-3D detection code (MIT, notice in `third_party/auro3d`).

## Style findings (not changed; one tracker issue, #184)

- Ruff: 13 unused imports and 1 unused f-string (tests), 11 unused variables, 9 `raise` without `from`, 9 unused loop variables, 1 blind `assertRaises(Exception)`, 1 `try/except/pass` in a test, `time` shadowed by a loop variable in `serialize_subrip_overlaps`. Seven blind `except Exception` handlers are top-level reporters or carry a comment saying why (#181).
- SwiftLint: 7 `line_length` and 34 `identifier_name` errors, 4 `cyclomatic_complexity`, 2 `file_length`, 2 `type_body_length`, 2 `function_body_length`, many warnings. `force_try` in `pgs_ocr.swift:77` (serialising finite numbers; cannot fail) and in a test; `optional_data_string_conversion` on five `String(decoding:)` calls (the rule is mistaken: that call is not optional).

## Not scanned

- CodeQL (licence, run plan section 2), osv-scanner and pip-audit (no dependency manifest; Python uses only the standard library). The CVE lookup was made later (section "Known faults in the bundled tools" below).
- The parsers of untrusted boxes, EBML and transport-stream packets were not audited line by line here; only the tools' output and the XML, assert and URL paths were. They were fuzzed later (section "Fuzzing" below).
- `codesign --verify` and `plutil -lint` on a built app: no build was made.
- The Swift code was type-checked, not run; no app launch. Tools under `tools/` other than `check_decisions_recorded.py` are Swift or the decision check only.
- `swiftc` warnings were checked with `-typecheck`, not with the `-O` release build.

## Later changes to the same files (#185, same sitting)

The review fixes for #185 touched `src/engine/remux_helper.py` too (a per-clip PCM hole check before a join into MP4 or MOV, and a refusal of MKV chapters stored out of order; tests in `tests/test_review_185.py`; the AAC hole is #186). They are separate commits from the scan fixes above.

## Fuzzing (#190, D-092, 2 December 2026, not yet reviewed)

`tests/test_fuzz_parsers.py` feeds each parser mutated copies of small generated files (an MP4 and a MOV with H.264, AAC, chapters, tags and (MP4) a cover; an MKV with chapters, tags, an attachment and two sound tracks; a transport stream and a Blu-ray style stream with a programme guide; a few hand-built minimal inputs). Mutations: bit flips, overwritten bytes, wrong box sizes, unknown or maximum EBML sizes, short files, repeated slices, inserted bytes, and for transport streams shifted packets, broken sync bytes, over-long adaptation fields and over-long section lengths. Every call is limited to 2 seconds and to the larger of 64 MB and 50 times its input in memory, and must not start a program (each call replaces `subprocess.run`, `Popen` and `check_output` with a function that fails). Any exception except `ValueError` is a finding (`UnicodeError` too). The harness tests itself: one test per kind of fault it must notice.

Targets (every one ran without starting a program, so none was taken off the list): `library_metadata` `atoms`, `find_boxes`, `mp4_movie_index`, `mp4_track_properties`, `mp4_cover_details`, `read_apple_tags`, `sample_counts`; `mp4_edits` `read_movie`, `uneven_tracks`, `hidden_pictures`, `sample_times`, `edit_entries`; `recording_details.inventory`; `picture_shapes.sample_table`; `matroska_details` `parse`, `read`, `blocks`, `frame_digests`, `attachment_data`; `ts_segments` `packet_layout`, `scan`, `read_stamp`, `_cuts`, `find_cuts`; `broadcast_guide` `decode_text`, `sections`, `tags_of`, `read_file`, `descriptors`; `remux_helper` `transport_start`, `raw_packets`, `pmt_pids`.

Found and fixed (each with a small regression test in the same file): a box header cut short in `find_boxes` and `atoms` (a `struct.error`); a movie missing its header box, its media box or its sample tables raising `KeyError` out of `inventory`, `hidden_pictures`, `uneven_tracks`, `sample_times`, `edit_entries`, `sample_counts`, `mp4_track_properties`, `mp4_cover_details` and `read_apple_tags` (now a plain `ValueError` through `damaged_input.plain_damage`); a track with no sample-size table in `sample_counts` (a `TypeError`); a programme association table packet with no table in it in `pmt_pids` (an `IndexError`). The Matroska and transport-stream readers (`matroska_details`, `ts_segments`, `broadcast_guide`) had nothing to fix.

Normal suite: 60 inputs or 3 seconds per target. One long run was made at the end of this bundle: up to 5,000 inputs or 40 seconds per target, seed 190, 44 tests, 154 seconds, no finding left. That is about 2 minutes of damage per parser on one Mac, not a proof; the real files of the owner were not used.

Not done: the transport-stream readers `transport_start` and `raw_packets` accept a RuntimeError as their documented plain refusal; `pmt_pids` still reads only the first programme association packet (B7 item 18 widens that).

## Known faults in the bundled tools (#190 part 2, looked up 2 December 2026)

Public sources only (the FFmpeg security page, MKVToolNix NEWS, Debian and NVD trackers, Cisco Talos, Qt advisories, VulnCheck, GitHub advisories); only tool names and versions were searched.

- **FFmpeg 9.0.2** (the local build bundles `ffmpeg-fdk` 9.0.2; the release archive uses the user's own FFmpeg, Homebrew 9.0.2 here). CVE-2026-125269 (double free in `cbs_sei.c` through `h264_metadata` with `display_orientation=insert`; HIGH 7.0): not reachable, the app never uses `h264_metadata`. CVE-2026-107676 (up to 3 bytes of uninitialised memory written into an output by `av_dynamic_hdr_plus_to_t35()` when copying HDR10+ data from MKV or HEVC/AV1; medium 4.8): reachable, low. A remux or join of HDR10+ video may write a few stray bytes of the app's memory into the HDR10+ data of the output. Needs action but does not block the release: tracker issue #198; rebuild the local FFmpeg and say which FFmpeg is needed once a fixed 9.0.x or later release exists (none was found on 2 December). Four more numbers (CVE-2026-107675, -107677, -107678, -107696) were listed by an aggregator for 9.0.2 and were not confirmed from a primary source.
- **MKVToolNix (103.0 until 2 December 2026, 104.0 from then, D-118)**: CVE-2026-90783 (AVI index overflow, fixed in 102.0) does not apply. 104.0 (22 November 2026) fixes `mkvextract attachments` without a name writing outside the folder: not reachable, the app reads attachments itself. The pin moved to 104.0 on 2 December 2026 (owner decision Q1, D-118).
- **Qt Core (6.11.1 until 2 December 2026, 6.11.2 in the official MKVToolNix 104.0 now bundled)**: CVE-2026-107157 (CBOR out-of-bounds read, fixed in 6.11.2), CVE-2026-78253 (XML reader stack exhaustion, fixed in 6.11.2), CVE-2026-101201 (JSON out-of-bounds read, crash, fixed in 6.11.3), CVE-2026-16762 (XML, CPU exhaustion, fixed in 6.11.2). Unlikely to be reachable: measured on 2 December 2026, `nm -u` on the bundled 103.0 tools shows no Qt JSON, CBOR or XML symbols imported (MKVToolNix uses pugixml and nlohmann-json). No official MKVToolNix release uses Qt 6.11.3; 104.0 uses 6.11.2, which fixes CVE-2026-107157, CVE-2026-78253 and CVE-2026-16762; only CVE-2026-101201 (JSON) remains, and the programs cannot reach it. Owner decision Q1 (issue #234, D-118): bundle 104.0, and move again when an official release ships Qt 6.11.3 or later. The build now fails if a bundled program imports Qt JSON, CBOR, XML or DOM symbols (`tools/audit-checks/check_mkvtoolnix_qt_imports.py`); measured on the official 104.0 programs on 2 December 2026: none. Tracker issue #199.
- **MediaInfo CLI 26.10**: the Talos faults in 26.01 (CVE-2026-25104, -25713, -28764, -22554) and three fixed in 26.10 (CVE-2026-132754, -132755, the `tfsxml_leave` over-read) are all at or before the bundled version: none applies.
- **dovi_tool 2.3.4** and **hdr10plus_tool 1.7.2**: no CVE and no GitHub security advisory found. Their Rust libraries were not audited (no `cargo audit`; the source is not here).

Not covered: the FDK AAC library version inside the local build (record it at the release step); the libraries (x264, x265, libopus and others) of the user's own FFmpeg.
