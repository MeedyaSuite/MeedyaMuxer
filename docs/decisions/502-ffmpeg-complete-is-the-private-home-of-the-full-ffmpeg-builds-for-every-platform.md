# D-502 · FFmpeg-complete is the private home of the full FFmpeg builds for every platform

**Date:** 2026-12-22
**Status:** in force

**Question:** Where should the "full" FFmpeg (every component, any licence, D-499 to D-501) live so all associated apps and the owner can use it?
**Answer:** The full FFmpeg is built for each platform and kept in the private repository MeedyaSuite/FFmpeg-complete as the reference point for all associated MeedyaSuite apps, and for manual download and install by the owner only, for testing. That was the intended purpose of that repository. MeedyaMuxer's `tools/build-plus-ffmpeg.zsh` is the macOS arm64 recipe to feed into it, not a rival. Uploading binaries or creating a release there needs the owner's explicit approval at the time (that repository's own rule); nothing is published outside the owner.
**Rules out:** each app growing its own separate full-FFmpeg recipe without reference to FFmpeg-complete; giving the builds to anyone but the owner.
**Where:** FFmpeg-complete issue #10 (Plus FFmpeg) and its docs/PLUS-FFMPEG.md; MeedyaMuxer issue #674.
**Refines:** [D-501](501-every-internal-qa-build-of-every-meedyasuite-product-carries-every-ffmpeg-component-now-and-in-future.md)
**Supersedes:** none.
**Refined by:** [D-503](503-ffmpeg-complete-watches-for-ffmpeg-releases-and-builds-every-platform-automatically-and-apps-fetch-from-it.md) (automatic builds; apps fetch from it).
