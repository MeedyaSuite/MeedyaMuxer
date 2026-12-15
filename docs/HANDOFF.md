# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 15 December 2026. Nothing below is published, tagged, merged or in a pull request.

## Where the work is

Branch chain (each built on the one before; all pushed): `b86-int` (071825e, build 86 plus the Prince of Egypt remux fixes D-418 to D-427) then `b86-tools` (d9afe9b, pinned tool fetch, public build refuses FDK AAC, exact HDR chapter pictures with bundled zscale, D-428, #583) then `b86-fixes` (399a9c2, small review fixes #584/#581/#579). Newest: `b87-dv` (39f490f: D-430 FFmpeg link, D-431 dovi_tool offered once per queue, D-432) then `b87-ffmpeg` (b467888, the head: D-433/D-434, bundled LGPL ffmpeg/ffprobe in the standard app with an automatic choice, Opus-checked twice, last text fix not re-checked). Public LGPL FFmpeg 9.1 product: FFmpeg-complete `plus-ffmpeg-fdk` 782095d, archive in Build Infrastructure/Staging/FFmpeg-complete-public/20261215T195807Z/ (not published). Issue #590.

## Not verified

The notarised test pair in `build/test/` was rebuilt from `b87-ffmpeg` (e017d82, includes the public FFmpeg in the standard app; notarised and accepted) but BEFORE the caption fix b467888 and without the analysis helper (needs the owner's key via MEEDYA_ANALYSIS_HELPER_BUILD, so no 'Keep a summary'). Its version still says 0.35.0 build 86. Not seen in a window: the Settings picker, the players, the Dolby Vision screens; no real-file Dolby Vision check (#582); IAMF-with-Opus read-back with the new FFmpeg; full test suite.

## Waiting on the owner

- Try the test pair; approve rebuilding the pair from the head of `b87-ffmpeg`; decide the build number for this work (A18: counts up, now shows 86).
- Decisions: GitHub setting "Allow Actions to create and approve pull requests" or a GitHub App for MeedyaSuite-tools and FFmpeg-complete; approve creating private repo `MeedyaSuite/MeedyaSuite-tools-private`; every merge, PR to `alpha` and release.
- Sibling branches (not in this repo): MeedyaSuite-tools `tools-grouped-updates` (7bcef1a) and `tools-notices-and-new-tools` (96177d7); FFmpeg-complete `plus-ffmpeg-fdk` (505a029). The Plus FFmpeg 9.1 candidate built and passed its check on this Mac (staging folder, private, never published). Trackers: MeedyaSuite-tools #32 to #38, FFmpeg-complete #10, MeedyaMuxer #583 and #589.

## Next

Rebuild and try the test pair; Opus review of `b86-fixes`; wire `BuildApp.command` and `make_test_build.zsh` to `tools/fetch_tools.zsh` once real pins exist (#583); real-file Dolby Vision checks (#582); build 87 per-language IAMF (#580). Next free decision number: D-430.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
