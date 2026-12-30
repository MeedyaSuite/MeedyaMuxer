# Resume guide

**Closed:** replaced by `docs/HANDOFF.md`, `docs/BUILDING.md` and the README. It names an old repository and old state.

For any model or tool (Claude, Codex, Ollama, Grok, Gemini or another) that has never seen this project. Plain English. Nothing here depends on one tool's memory. Last refreshed 3 December 2026.

## What the project is

MeedyaMuxer (repository name MacRemuxHelper) is a Mac app that copies, remuxes, joins and tags video and sound files without re-encoding, and proves every copy track by track. The work is Python in `src/` (the worker, called by a Swift app) with tests in `tests/` that run real FFmpeg and MKVToolNix on generated clips.

## How to start (read in this order)

1. `docs/HANDOFF.md`: where the work is now.
2. `docs/plans/run-plan.md`: the whole run, package by package, and the release procedure (section 7).
3. `docs/plans/ux-design-217-219.md`: the one design whose work is only partly built (P3-A, P3-B, P1-B, P3-C are not built). The finished plans are in `docs/plans/history/` (issues-187-196, chapter-editor-and-release-items, chapter-pictures-and-language-tags, image-limits-and-conversion, and older ones), each with a one-line status at the top; read them for background only. `docs/plans/register-check.md` and `docs/plans/security-scan-report.md` are dated reports kept in place because issues link to them.
4. `docs/decisions/README.md`: every recorded decision, one file each. Search it before asking the owner anything.
5. `docs/plans/history/`: finished plans, for background only. A few decision records and code comments still name the old place (`docs/plans/<name>.md`); look in `history/`.
6. `docs/USER_GUIDE.md` and `docs/PROJECT_PLAN.md` (last section): what users are told and what was built.

## Working rules, in short

- Planning, design and review use the strongest model available at high effort. Building uses a mid or cheap model at medium effort. Gathering facts may use a cheap model.
- One builder changes the tree at a time. Reviews run read-only on a frozen copy of the commit.
- Risky work (writing file indexes, joins, anything that replaces files on disk) gets an independent review by a model at least as strong as the builder.
- A problem is serious if it loses data, is a security fault, gives a user a wrong output, or breaks the build. Fix serious ones and re-check only the fixes. Smaller findings become tracker issues. If a third round still finds serious problems, change the approach (smaller scope or simpler design).
- Decisions: one file each in `docs/decisions/`, a row in its README, and `MINIMUM_ROWS` raised in `tools/audit-checks/check_decisions_recorded.py`. Write `**Supersedes:** nothing.` exactly, unless the old file gets a `**Superseded in part by:**` line. Never edit an old decision; a new one names it.
- Anything deferred, undecided or moved to later gets a tracker issue in the same step. Never close an issue; the owner closes at release.
- Nothing is merged or deleted without the owner's explicit approval, and a final (non-pre) release, a tag on `main`, `alpha`, `beta` or `release-candidate`, or making the repository public also needs it. The one standing exception is D-134: a notarised build that passed its checks is published as a GitHub pre-release. Commit and push finished work to the working branch `feature/audio-formats` only; never to `main`, `alpha`, `beta` or `release-candidate`; never force-push. Commit messages say whether the work is reviewed.
- The owner's own media files are never touched unless explicitly allowed, and then read-only, with their paths never written into the repository. Tests use generated files only.
- Never read, print or store credentials. The notarisation profile name `MWBMPartners-Notary` is a name, not a secret.
- Write for users in plain everyday English, and report what was tested, what failed and what was not tested.
- In hand-written SQL, put backticks round every table and column name.

## How to run things

- Full tests: `python3 -m unittest discover -s tests -q`, 30 to 45 minutes (1671 tests at the last full run, `2bcb0f8`, with `/usr/bin/python3` 3.9.6, which is the Python the app uses). Run it in the background. Set `HOME` and `TMPDIR` to scratch folders first, so nothing is written to the real `~/Library/Logs`.
- One test file: `python3 -m unittest tests.test_shape_joins_b6 -q`.
- Decision check: `python3 tools/audit-checks/check_decisions_recorded.py`. Guide checks: `python3 -m unittest tests.test_user_guide tests.test_guide_text_181 tests.test_broadcast_guide` (a few seconds; run with `PYTHONPATH=src`). The guide's rules: only `##` and `###` headings, paragraphs and single-level lists.
- Swift type-check: the `swiftc` lines in `BuildApp.command` (flags `-parse-as-library -swift-version 5 -O -target <arch>-apple-macos13.0 -module-cache-path <scratch>`), pointed at the files in `src/`. Do not run a release build for this.
- GitHub: `gh issue comment` may fail; the fallback is `gh api repos/MeedyaSuite/MacRemuxHelper/issues/N/comments -f body="..." --jq .html_url`. `gh` may need the real home folder, so use it only for those calls.
- Scratch work and frozen review copies live in the session's scratch folder (outside the repository), never in the work tree. Delete your own large test files when done.
- No app launch, no sound playback.

## Release procedure

Follow `docs/plans/run-plan.md` section 7 and D-095 and D-098. In short: build in the work worktree with `./BuildApp.command --release` (only when the owner's plan says a release build is due); `tools/make_dmg.zsh` then builds, notarises and staples the DMG from the stapled app and checks the app inside (D-135; the ZIP is not published); notarisation runs automatically when the keychain profile exists and stops the build on any failure other than a missing profile; check the extracted ZIP in a fresh folder (code signature, version, no FDK encoder, setup and the README smoke test); copy into the main checkout's `build/release/`, which holds only the newest build (D-137: the older build's files are replaced, not archived in `previous-*` folders; GitHub pre-releases are the archive; existing `previous-*` folders stay until the owner agrees to delete them); record SHA-256 values in HANDOFF; then publish it as a GitHub pre-release with `gh release create v<version>-build<N> -R MeedyaSuite/MacRemuxHelper --target <full sha> --prerelease --notes-file <notes> <dmg> <dmg>.sha256` (D-134; only if notarised; tag on the build's source commit), and check by downloading the DMG asset and comparing its SHA-256. No final release, protected-branch tag, pull request or merge.

## Worktrees

- `MacRemuxHelper`: the main checkout. Its `build/release/` holds only the newest build, replacing the older one only when that is published or agreed discardable (D-137, D-138). Do not edit it.
- `MacRemuxHelper-apac`: the work worktree; the branch it is on is named in `docs/HANDOFF.md`. All current work happens here.
- `MacRemuxHelper-apac-main`: a worktree for pull request #61, the APAC refusal on `main`. Cleanup proposed after #61 merges.
- `MacRemuxHelper-hdr-merge`: an old trial (`hdr-merge-trial`). Cleanup proposed.
- `MacRemuxHelper-swift-port`: the paused Swift port (`port/swift`). Kept.

## If you are a small local model

Safe for you: editing documents, posting tracker comments from text you are given, running tests and reporting the results exactly, listing files and issues, checking that links and numbers in documents match. Needs a stronger model: design, choosing between options, writing or changing code that writes file indexes, joins, trims or replaces files, any security question, and every review of risky work. You must never be the only reviewer of risky work. If a task is unclear or needs the owner, stop and hand back a question that defines every term it uses.
