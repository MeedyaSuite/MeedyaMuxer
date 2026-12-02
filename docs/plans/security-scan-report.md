# P40 security and code-validity scan report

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
| ShellCheck | 0.11.0 | `shellcheck -s bash -S warning BuildApp.command Launch.command src/build_fdk_ffmpeg.zsh`, and `zsh -n` on each | clean, `zsh -n` passes | unchanged |
| SwiftLint | 0.65.1 | `swiftlint lint --reporter json src tools tests/*.swift` | 193 (53 serious) | unchanged (style, see below) |
| swiftc | Xcode's | `swiftc -typecheck` with the `BuildApp.command` flags on the five app programs, `pgs_ocr.swift`, `shapecheck.swift` | no warnings or errors | unchanged |
| clang analyzer | Xcode's | `clang --analyze -I/opt/homebrew/include src/compact_flac.c src/pgs_images.c` | nothing | nothing |
| compile | Python 3.14 | `python3 -X dev -W error -m compileall -q -f src tests` | passes | passes |

Semgrep needed `--timeout 0 --max-target-bytes 0`: the three largest files (`remux_helper.py`, `library_metadata.py`, `mp4_edits.py`) timed out under the defaults, so the first
run silently skipped them. The 79 results were all reviewed.

## Real findings, fixed (each its own commit, none yet reviewed)

| # | Finding | Tool | Fix | Commit |
|---|---|---|---|---|
| 1 | Tags and chapters that MKVToolNix writes out of a file were parsed with the standard XML reader, which accepts a document that declares nested entities (the "billion laughs" expansion). Five places. | Bandit B314, Ruff S314, Semgrep use-defused-xml | New `src/safe_xml.py` refuses entity declarations (MKVToolNix's own harmless `<!DOCTYPE ... SYSTEM "matroskatags.dtd">` line is still accepted); used at all five places; added to the `BuildApp.command` copy list. Tests: `tests/test_security_scan.py` (5). | `5d8a7c2` |
| 2 | In `flac_removal.py`, two `assert` statements carried the calls into the native helper (`lib.ranges`, `lib.copy_filtered`). Python drops asserts under `-O`, which would skip the work and leave a damaged file. Seven more asserts were checks on untrusted file data. | Ruff S101 | All nine are now `require(...)` checks that stop with a plain message. Tried end to end on a generated MP4 with AAC and FLAC tracks (FLAC removed, file decodes). Tests: no `assert` left in the file, and `require`. | `a2f475f` |
| 3 | `catalog_json` sends the user's key or session token, and `urllib` keeps the `Authorization` header on a redirect, so a redirect to another host or to plain HTTP would carry the token. | Bandit B310 (reasoned further by hand) | `StayOnServer` redirect handler refuses redirects to another host or to non-HTTPS; a non-HTTPS root is refused before anything is sent. Tests (4). | `6c95902` |

## Suppressions added (all narrow, all commented in the code)

| Where | Rule | Why |
|---|---|---|
| `src/library_metadata.py` three `urlopen` calls and the request line | Ruff S310, Bandit B310 | The scheme and host were checked just above each one (HTTPS only; `tv.apple.com`; `image.tmdb.org` or `*.mzstatic.com`, port 443, no credentials). |
| `src/safe_xml.py` | S314, B314 | `_check()` has just refused entity declarations, which is the unsafe part. |
| `src/remux_helper.py:3974` | S105, B105 | `token` is a subtitle markup tag such as `</font>`, not a password. |
| `src/library_metadata.py`, `src/inventory.py` | S324, B324 | Not a suppression: `hashlib.md5(..., usedforsecurity=False)`. The MD5 is a field in the VSMeta format and the MD5 of an empty string, not a security use. |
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
- Bundled MKVToolNix 103.0 (GPL-2.0-or-later, notice and `COPYING` in `third_party/mkvtoolnix`): the build checks the files against `SHA256SUMS` before bundling. Auro-3D detection code (MIT, notice in `third_party/auro3d`).

## Style findings (not changed; one tracker issue, #184)

- Ruff: 13 unused imports and 1 unused f-string (tests), 11 unused variables, 9 `raise` without `from`, 9 unused loop variables, 1 blind `assertRaises(Exception)`, 1 `try/except/pass` in a test, `time` shadowed by a loop variable in `serialize_subrip_overlaps`. Seven blind `except Exception` handlers are top-level reporters or carry a comment saying why (#181).
- SwiftLint: 7 `line_length` and 34 `identifier_name` errors, 4 `cyclomatic_complexity`, 2 `file_length`, 2 `type_body_length`, 2 `function_body_length`, many warnings. `force_try` in `pgs_ocr.swift:77` (serialising finite numbers; cannot fail) and in a test; `optional_data_string_conversion` on five `String(decoding:)` calls (the rule is mistaken: that call is not optional).

## Not scanned

- CodeQL (licence, run plan section 2), osv-scanner and pip-audit (no dependency manifest; Python uses only the standard library). No CVE lookup was made for MKVToolNix 103.0, FFmpeg, MediaInfo, `dovi_tool` or `hdr10plus_tool`.
- The parsers of untrusted boxes, EBML and transport-stream packets were not fuzzed and not audited line by line here; only the tools' output and the XML, assert and URL paths were. A fuzz pass over `library_metadata`, `mp4_edits`, `recording_details` and `ts_segments` is a sensible later package.
- `codesign --verify` and `plutil -lint` on a built app: no build was made.
- The Swift code was type-checked, not run; no app launch. Tools under `tools/` other than `check_decisions_recorded.py` are Swift or the decision check only.
- `swiftc` warnings were checked with `-typecheck`, not with the `-O` release build.

## Later changes to the same files (#185, same sitting)

The review fixes for #185 touched `src/remux_helper.py` too (a per-clip PCM hole check before a join into MP4 or MOV, and a refusal of MKV chapters stored out of order; tests in `tests/test_review_185.py`; the AAC hole is #186). They are separate commits from the scan fixes above.
