# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 13 December 2026 (build 84 rebuilt, not published).

## Build 84 (v0.33.0 build 84): rebuilt on 13 December with more work; owner re-testing; publish NOT approved

Everything is on branch `wip` (HEAD `7a5f7a7`; version 84 / 0.33.0). The owner has not approved publishing (12 December: "Not yet, I want to test the local copy first"): nothing is merged to `alpha`, notarised or published. Newest test copies (git-ignored, not notarised, signed without Apple's timestamp): `build/test-build84c/MeedyaMuxer.app` and `build/test-build84c/MeedyaMuxer Plus.app` (private Plus copy with FDK AAC, D-333, never published). `build/test-build84b/` and `build/test-build84/` are older. `/Applications/MeedyaSuite` is the owner's own install: do not touch it.

Added since the first build 84 (decisions D-366 to D-377, all on `wip`): approximate HDR chapter pictures and the fix for pictures lost between "Use These Chapters" and the remux (#548, D-367/368; the installed first copy still has that bug); chapter end times filled in the remux editor (#549, D-369); automatic chapter pictures for an input file's chapters, setting on by default, per-file switch, Generate Chapter Pictures button (#551, D-370/373); smarter frame choice: not blank, no text, looks up to N seconds (#547, D-374); MKV attachments kept in the .meedyameta file for MP4/M4V/MOV (#552, D-371); season artwork named for the season, biggest artwork only, embedded too, replaced on reprocess (#554, D-375/376); picture ceilings 10000/4320 and frame grabs follow the chapter size setting (#555, D-377); small review fixes (#532 #533 #534 #541 #542 #546); fix for FFmpeg 9.1 chapter clock overflow that broke MP4 remuxes with chapters over about 358 s (found from three failed owner jobs; #559); fix for a second track-links box that made Apple's player drop tracks.

Testing: full suite 298 modules, green on the merged tree except the known environment items; Swift typecheck 0 errors; Opus whole-diff review found nothing serious (smaller findings: #557, #558, #556, #559). NOT done: nobody has clicked any new screen in the real app; no live Apple/TMDB artwork request was made (the large Apple address forms are unverified); trims, joins and MOV may still hit the chapter clock fault (#559).

Added 13 December (merged, full suite 300 modules green, Opus review done, smaller findings in #560): failed-job reason in Finished Jobs and Put Back in Queue (D-378), remembered "picture for each new chapter" tick box (D-379), plainer chapter-check message, trimmed job's last chapter picture limited to the cut end, old different-type artwork named as no longer used (D-380), large poster embedded as MKV cover with an existing cover swapped (D-381, owner's choice), chapter-clock tests for trim, join and MOV (all passed, #559).

Notarised internal test copies (owner asked 13 December; built from `wip` 372c606, NOT merged to `alpha`, NEVER published): `build/test-build84-notarised/` holds `MeedyaMuxer.app` (taken from the notarised, stapled DMG), the DMG `MeedyaMuxer-0.33.0-build84-macOS-arm64.dmg` (SHA-256 `f9a8ab24603c1158fe5e1c2aef1cf8243fda47cf0fd2d7547e729302186ff582`) and `MeedyaMuxer Plus.app` (private FDK copy, re-signed with a secure timestamp by hand and notarised separately; the build itself does not notarise Plus). Apple accepted app, DMG and Plus. A publish still needs the owner's approval and a fresh build from `alpha` (different checksum).

Standing rule from 13 December (D-383, issue #563): every internal test build, normal app and private Plus copy, goes in `build/test/` (git-ignored) and is always notarised; the older `build/test-build84*` folders stay until the owner approves removing them.

Next: owner tests `build/test-build84-notarised` (or the unnotarised `build/test-build84c`); on approval PR `wip` to `alpha`, release procedure in [plans/run-plan.md](plans/run-plan.md) section 7 (notarise, verify from the mounted DMG, publish the pre-release). Build 85 candidates: #556, #557, #558, #559, #539, #540, #545, #536, #514, #488, saving the queue across a quit, OCR step 4.

## Previously: build 83 (v0.32.0) published 11 December 2026

DMG SHA-256 `9cb25f5fb1cda3059a3580d074ecf4fe14b5ae1797b8cd8d3799a989d5cb802a` (pre-release `v0.32.0-build83-alpha`). Local `build/release/` still holds build 83 and the private Plus copy until build 84 replaces them.

## Waiting on the owner

Build 84 publish approval; real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). The 4K join of 10 December is not frame-exact (#520) and has no catalog tags (#521): keep its sources until re-joined.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
