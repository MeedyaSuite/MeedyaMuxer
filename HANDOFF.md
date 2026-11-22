# Handoff

On `main` at `cc85468`, the local change fixes queue inspection under system Python and pins the window contents to the top. The reported episode passed the bundled worker probe and showed enabled track controls in the native window. The queue shows errors and offers retry.

Remaining work is tracked in the [project plan](PROJECT_PLAN.md). Continue graphical player and Finder verification, hardware routing and fallback, dynamic CEA placement, bitmap repositioning and teletext. Vision still returns a CVPixelBuffer error on the bitmap fixtures in the automated session. Authenticated metadata verification needs credentials, and Video Station import needs a running target.
