# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 15 December 2026. Nothing below is published, tagged, merged or in a pull request.

## Where the work is

Branch chain (each built on the one before; all pushed): `b86-int` (071825e, build 86 plus the Prince of Egypt remux fixes D-418 to D-427) then `b86-tools` (d9afe9b, pinned tool fetch, public build refuses FDK AAC, exact HDR chapter pictures with bundled zscale, D-428, #583) then `b86-fixes` (399a9c2, small review fixes #584/#581/#579) then `b87-dv` (b383be1, Dolby Vision 7 to 8.1, D-429, #582). `b87-dv` holds everything. Opus reviews: remux fixes and tools fetch reviewed and fixed; `b86-fixes` not yet reviewed; Dolby Vision python and Swift halves reviewed, no serious findings, follow-ups in #589. Version still 0.35.0 build 86 in `BuildApp.command` (a release from `b87-dv` would be a later build number: A18).

## Not verified

The notarised test pair in `build/test/` is OLD (built before this work). Real-film checks of the Dolby Vision change, every new screen by hand, the new Plus FFmpeg inside MeedyaMuxer (IAMF with Opus read-back), and the full test suite on the merged tree have not been done.

## Waiting on the owner

- Re-store the notary login (`xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <Apple ID> --team-id Y5XK559SV9`); then rebuild the test pair with `tools/make_test_build.zsh` from `b87-dv`.
- Decisions: address and three-year wording for the FFmpeg written offer on the Credits page (D-421); GitHub setting "Allow Actions to create and approve pull requests" or a GitHub App for MeedyaSuite-tools and FFmpeg-complete; approve creating private repo `MeedyaSuite/MeedyaSuite-tools-private`; every merge, PR to `alpha` and release.
- Sibling branches (not in this repo): MeedyaSuite-tools `tools-grouped-updates` (7bcef1a) and `tools-notices-and-new-tools` (96177d7); FFmpeg-complete `plus-ffmpeg-fdk` (505a029). The Plus FFmpeg 9.1 candidate built and passed its check on this Mac (staging folder, private, never published). Trackers: MeedyaSuite-tools #32 to #38, FFmpeg-complete #10, MeedyaMuxer #583 and #589.

## Next

Rebuild and try the test pair; Opus review of `b86-fixes`; wire `BuildApp.command` and `make_test_build.zsh` to `tools/fetch_tools.zsh` once real pins exist (#583); real-file Dolby Vision checks (#582); build 87 per-language IAMF (#580). Next free decision number: D-430.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
