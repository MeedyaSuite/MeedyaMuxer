# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 14 December 2026 (build 85 built; chapters with IAMF added after).

## Build 85 (v0.34.0 build 85): built, tested, NOT published

- Branch `b85-int` (also `wip` once fast-forwarded), version bumped in `BuildApp.command`. Full suite 306 modules, 0 failed (before the last queue fix; the queue, picture, guide and build-list modules were re-run after it, all OK), Swift typecheck 0 errors. Two Opus reviews: the core crate (one serious finding fixed, pushed to MeedyaSuite-core `feature/work-in-progress`) and the whole build (two serious saved-queue findings fixed in `b85-fix-queue`); smaller findings are in #566.
- Contents: saved waiting queue (D-390, D-387), artwork fixes, AAC quality (D-384), Opus quality and dialogue loudness for IAMF, one IAMF track per file from the main role and original language, lossless then lossy by channels (D-392, D-393), chapter-analysis summary in `.meedyameta` with the bundled helper `meedya-analysis-block` (D-386, D-388, D-389), OCR music-note matcher (D-391), test-build script (`tools/make_test_build.zsh`), chapter-delete and last-chapter-end fixes, automatic removal of very short blank chapters (D-394), and reprocessing a file replaces its own earlier sidecars safely (D-395).
- Notarised internal test pair in `build/test/`: `MeedyaMuxer.app` and `MeedyaMuxerPlus.app` (build 85, helper bundled). The older `MeedyaMuxer Plus.app` there is build 84 and can go once the owner agrees.
- The real analysis key is outside every repository in `Build Infrastructure/Config/meedyameta-analysis-key/`; the helper is built from MeedyaSuite-core (`cargo build --profile release-helper -p meedya-analysis-block` with `MEEDYA_ANALYSIS_KEY_FILE` and `MEEDYA_ANALYSIS_KEY_ID=1`) and passed to the build as `MEEDYA_ANALYSIS_HELPER_BUILD` (the program file, not a folder).
- Not verified: the new screens by hand, queue restore after a real quit or crash, FDK path (not installed here), a real dialnorm other than -31, live artwork look-ups, real TrueHD, IAMF playback on a device, OCR on real disc subtitles.
- Chapters with IAMF inside (D-397, 14 December, on `wip`, not yet reviewed, not in the notarised test pair): FFmpeg writes the IAMF movie with no chapters and `chapter_picture_step` adds them from the deferred list; any failure re-runs the job without IAMF. Tests: `tests/test_b85_iamf_with_chapters.py`.
- Register: highest decision D-397 (D-396 point 2 superseded); a failed IAMF check never loses the job; next free number D-398.

## Next

Owner tests build 85. Then, with the owner's approval: PR `wip` into `alpha`, release build, publish (procedure in `plans/run-plan.md` section 7). Build 86 candidates: #566 (smaller findings), #561 (IAMF track per language needs its own MP4 writer), #565 (OCR step 5, after real-disc numbers), #503 (queued look-up-and-tag jobs), #540, #550.

## Waiting on the owner


Real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488); whether the old `build/test-build84*` folders can go. The 4K join of 10 December is not frame-exact (#520) and has no catalog tags (#521).

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
