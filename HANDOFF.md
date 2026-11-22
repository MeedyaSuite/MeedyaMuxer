# Handoff

The local changes verify stereoscopic video metadata and all copied video streams. The full reported Avengers MKV passed at 30 tracks, with both MV-HEVC views and StereoMode 13 retained. The queue flags the unsafe MP4 mapping. Synthetic packed stereo passed MKV/MP4 round trips and a separate lacing fixture passed detection. Playback and a real H.264 MVC fixture remain open. See the [project plan](PROJECT_PLAN.md).

Remaining work is tracked in the [project plan](PROJECT_PLAN.md). Continue graphical player and Finder verification, hardware routing and fallback, dynamic CEA placement, bitmap repositioning and teletext. Vision still returns a CVPixelBuffer error on the bitmap fixtures in the automated session. Authenticated metadata verification needs credentials, and Video Station import needs a running target.
