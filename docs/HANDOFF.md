# Handoff

Local branch `main` is at `7bf4d5e` with uncommitted Joining changes. Signed v0.4.18 build `20261124-082323` is at `build/Meedya Remux Helper.app`. Build from the repo root with `./BuildApp.command`. [Requirements and usage](../README.md)

- `src/MacRemuxHelperApp.swift` adds the Joining tab, Up/Down clip order controls, the Remuxing handoff and Liquid Glass primary buttons on supported systems. `src/remux_helper.py` stages an MKV and verifies copied packets, timing and chapters before publishing.
- Signed-worker checks covered mixed video-only and matching H.264/AC-3 inputs, MP4 and MOV remux, a single clip, aspect-ratio and channel-count mismatches, a dropped audio packet, a destination collision and chapter title and timing readback. The app UI verified file selection, both order buttons, the order used by the worker and the Remuxing handoff.
- Start the next session by reviewing the local diff. Then test playback across seams. Investigate mixed-container AC-3 boundary packet loss and dynamic geometry/layout separately. The owner controls publication. [Project plan](PROJECT_PLAN.md) · [Joining #22](https://github.com/MeedyaSuite/MacRemuxHelper/issues/22) · [Dynamic parameters #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23)
