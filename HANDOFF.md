# Handoff

On `main` at `c949f48`, the working copy adds a SwiftUI batch queue, progress, automatic MP4 subtitle handling, single-output packaging, and SDH names for generated CEA. The episode produced one packaged MP4 with all four CEA tracks. A PGS/SRT fixture verified sidecar fallback and subtitle exclusion. Live Activities need a newer SDK. A live GUI fixture passed the file picker, input-aware option states, subtitle exclusion, output selection and completion at 100%. Multi-file GUI execution and successful automatic bitmap OCR remain open.

Remaining work is tracked in the [project plan](PROJECT_PLAN.md). Continue graphical player and Finder verification, hardware routing and fallback, dynamic CEA placement, bitmap repositioning and teletext. Vision still returns a CVPixelBuffer error on the bitmap fixtures in the automated session. Authenticated metadata verification and Video Station authoring need credentials and a tested target respectively.
