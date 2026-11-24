# Handoff

Local `main` is at `c82441f` with uncommitted changes for one-step Joining. Signed v0.4.19 build `20261124-084634` is at `build/Meedya Remux Helper.app`. Build with `./BuildApp.command`. [Requirements and usage](../README.md)

- Joining now exports MKV, MP4 or MOV directly. The worker stages a verified MKV and, when requested, runs the existing verified QuickTime remux before publishing. The FFmpeg fallback can join without MKVToolNix and recovered the mixed AC-3 case.
- Signed-worker checks covered the three containers with and without MKVToolNix discovery, the AC-3 retry, and chapter restoration. Gapped chapters can still fail QuickTime verification.
- Start the next session by reviewing the diff, then test the new picker and playback on both sides of a seam. Keep dynamic geometry and speaker-layout acceptance separate. The owner controls publication. [Project plan](PROJECT_PLAN.md) · [Joining #22](https://github.com/MeedyaSuite/MacRemuxHelper/issues/22) · [Dynamic parameters #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23)
