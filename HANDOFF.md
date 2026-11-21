# Handoff

On `main` at `8a86492`, the working copy adds independent video, audio, and subtitle/caption rename settings for custom remuxes and presets. MKV and MP4 remux and title-only fixtures passed, as did an existing CEA-608 captions-only remux. The native Settings and prompt still need a live GUI check.

Remaining work is tracked in the [project plan](PROJECT_PLAN.md). Continue graphical player and Finder verification, hardware routing and fallback, dynamic CEA placement, bitmap repositioning and teletext. Vision still returns a CVPixelBuffer error on the bitmap fixtures in the automated session. Authenticated metadata verification and Video Station authoring need credentials and a tested target respectively.
