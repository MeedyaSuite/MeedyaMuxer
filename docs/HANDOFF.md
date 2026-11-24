# Handoff

The `v0.5.0` release is built locally. The release ZIP is `build/release/Meedya-Remux-Helper-macOS-arm64.zip`, build `20261124-085420`. The normal FDK-enabled local app is at `build/Meedya Remux Helper.app`, build `20261124-085442`. Use `git rev-parse v0.5.0^{commit}` for the release commit. [GitHub release](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.5.0) · [Release instructions](../README.md#build-and-publish-a-github-release)

- The extracted release archive passed signature and version checks, 18 join exports and an AudioToolbox stereo encode probe. It uses external FFmpeg and carries no FDK binary. The release is ad hoc signed.
- Joining stages a verified MKV, then runs the verified QuickTime remux for MP4 or MOV. Normal completion and handled failures remove staging. Tests cover installed MKVToolNix, disabled MKVToolNix discovery, mixed AC-3 retry and chapter restoration.
- Start the next session by checking the current branch and tracker. Playback across seams, independent review, dynamic track changes and options for unsupported tracks remain open. The owner controls future publications. [Joining #22](https://github.com/MeedyaSuite/MacRemuxHelper/issues/22) · [Dynamic parameters #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23)
