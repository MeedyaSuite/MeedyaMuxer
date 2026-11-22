# Handoff

The local app adds a split, independently scrollable Run Log and validates Apple TV candidates against the filename episode. Live Apple lookup matched the reported S03E07 and rejected S03E05. The native build exposed both scroll panes and the follow toggle. A long live log scroll remains to be exercised.

Remaining work is tracked in the [project plan](PROJECT_PLAN.md). Continue graphical player and Finder verification, hardware routing and fallback, dynamic CEA placement, bitmap repositioning and teletext. Vision still returns a CVPixelBuffer error on the bitmap fixtures in the automated session. Authenticated metadata verification needs credentials, and Video Station import needs a running target.
