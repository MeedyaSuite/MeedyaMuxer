# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 16 December 2026.

## Where the work is

Published: 0.36.0 build 87 as the alpha pre-release `v0.36.0-build87-alpha` (16 December 2026, source commit 3d43a9c on `alpha`, PR #592; D-435). App and DMG notarised and stapled; DMG sha256 0d3f0bac…c022d. The private Plus copy was not published (D-333); the notarised test pair is in `build/test/`. Next build number is 88 (A18). Open owner items are below; the release notes list what was not tested.

Branch `b87-ffmpeg` (head: see `git log`) holds everything: chapter and IAMF work, 7 to 8.1 conversion (D-429, D-431, D-437, D-438), the app's own LGPL FFmpeg and the automatic choice (D-432 to D-434), the private Plus FFmpeg pair (D-436), the FFmpeg source offer link (D-430). Full suite on the final head: 4,061 tests, 19 skipped, none failed.

Release inputs (built outside the repository, in the assistant's scratch folder, may be gone after a restart): public LGPL FFmpeg 9.1 archive from FFmpeg-complete (`Build Infrastructure/Staging/FFmpeg-complete-public/20261215T195807Z/`, sha256 626de8be…86bb59c); private FDK pair from `Build Infrastructure/Staging/FFmpeg-complete-plus/20261215T144548Z/ffmpeg-fdk-9.1-macos-arm64` (bin/ + notices/); the analysis helper and its notices from the earlier build in `.claude/worktrees/b86int/build/release/MeedyaMuxer.app/`. Environment names: `MEEDYA_FFMPEG_LGPL_BUILD`, `MEEDYA_FDK_BUILD` (folder with ffmpeg-fdk, ffprobe-fdk, "FDK Licenses"), `MEEDYA_ANALYSIS_HELPER_BUILD`, `MEEDYA_ANALYSIS_HELPER_NOTICES`.

## What was checked, and not

Checked: notarised test pair 0.36.0 build 87 in `build/test/` (normal and Plus; Apple accepted, stapled, Gatekeeper "Notarized Developer ID"); Plus holds the new FFmpeg 9.1 FDK pair, normal holds none; chooser run inside both apps; 7 to 8.1 on synthetic profile 7 files (MKV and MP4, MEL and FEL, damaged data, cancel, name clash, missing tool); IAMF tests with the new FFmpeg and the real decoder.
Not checked: any window (Settings "FFmpeg to use", players, Dolby Vision screens); a real profile 7 disc rip (none exists on this Mac); a Mac with no Homebrew FFmpeg; Intel and macOS 13.

## Waiting on the owner

- Try the test pair in `build/test/` and report on the screens.
- Decisions: GitHub setting "Allow Actions to create and approve pull requests" or a GitHub App for MeedyaSuite-tools and FFmpeg-complete; approve creating private repo `MeedyaSuite/MeedyaSuite-tools-private`; any move beyond alpha.

## Next

Minor follow-ups are issues: #590 (FFmpeg choice minor points), #583 (wire `tools/fetch_tools.zsh` once real pins exist; dovi_tool pin is a placeholder), #582 real-file Dolby Vision checks, #580 per-language IAMF. Strip temp build paths from the public SOURCE-OFFER.txt before any publication of the bundled FFmpeg (D-403). Next free decision number: D-439.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
