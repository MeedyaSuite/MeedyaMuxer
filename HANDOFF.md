# Handoff

On `main` at `c95c28b`, the working copy maps flagged audio description to its QuickTime track characteristic in MP4. The MKV-to-MP4-to-MKV test preserved the accessibility role and packet hashes. AVFoundation identified the narrated track and its selection option. A separate fixture verified a fallback reference alongside the audio-description tags.

Remaining work is tracked in the [project plan](PROJECT_PLAN.md). Continue graphical player and Finder verification, hardware routing and fallback, dynamic CEA placement, bitmap repositioning and teletext. Vision still returns a CVPixelBuffer error on the bitmap fixtures in the automated session. Authenticated metadata verification and Video Station authoring need credentials and a tested target respectively.
