# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 13 December 2026 (build 84 published).

## Build 84 (v0.33.0 build 84): PUBLISHED on 13 December 2026

- GitHub pre-release `v0.33.0-build84-alpha` (channel `alpha`), source commit `276417f` (merge of PR #562, `wip` into `alpha`). DMG SHA-256 `b9bc742fd217598daee7a6e427cf59e23297e9dc6ebe67c1a7ccc4f3110c76ee`; the DMG downloaded back matched. App, DMG and the app inside the DMG are Developer ID signed, notarised and stapled; no FDK in the published app.
- Checks: full suite 300 modules green on the final code, Swift typecheck 0 errors, Opus reviews, smoke test (two generated clips joined to a fast-start MP4) from the app in the DMG. Not tried: the new screens by hand, live Apple/TMDB artwork addresses, IAMF on a real device.
- Local copies: `build/release/` holds build 84 (DMG, `.sha256`, ZIP, notarisation record, notes) and the private Plus copy in `build/release/MeedyaMuxerPlus/` (notarised by hand, never published, D-333). Build 83's files were removed after the D-138 check (build 83 is published with the same SHA-256). `build/previous/` is untouched.
- Internal test builds: from now on in `build/test/` (git-ignored), normal app and Plus, always notarised (D-383, issue #563). `build/test/` now holds the build 84 pair. The older `build/test-build84*` folders stay until the owner approves removing them.
- Test build script (D-383, #563): `tools/make_test_build.zsh [--dry-run]` builds, re-signs the Plus copy, notarises it, checks both apps and puts them in `build/test/`; tested on stand-ins only, not yet run for real.
- Register: highest decision D-383; next free number D-384.

## Next: build 85

Candidates (issues): #561 (IAMF: an extra IAMF track per language and track type, loudness copied from the source), #560 (11 smaller findings from the last review), #556, #557, #558, #559, #539, #540, #545, #536, #514, #488, saving the queue across a quit, OCR step 4. Open questions for the owner are in #561 (AAC checking inside IAMF; D-312 holds AAC back).

## Waiting on the owner

Real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488); whether the old `build/test-build84*` folders can go. The 4K join of 10 December is not frame-exact (#520) and has no catalog tags (#521).

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
