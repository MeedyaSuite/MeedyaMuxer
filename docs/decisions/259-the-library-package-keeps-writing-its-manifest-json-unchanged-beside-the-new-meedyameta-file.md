# D-259 · The library package keeps writing its manifest.json unchanged beside the new .meedyameta file

**Date:** 2026-12-07
**Status:** in force

**Question:** Does the `.meedyameta` file replace the library package's `manifest.json`? (plan item S7)
**Answer:** Applied from "change nothing when unsure", not asked. `<stem>.manifest.json` keeps being written exactly as now. Retiring it, once the `.meedyameta` file holds everything it does, is a later decision with its own issue.
**Rules out:** removing or changing `manifest.json` as part of the sidecar work.
**Where:** `src/library_metadata.py` (unchanged); retirement deferred ([#422](https://github.com/MeedyaSuite/MacRemuxHelper/issues/422)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
**Refined by:** D-553
**Refined by:** [D-616](616-library-files-take-the-videos-name-in-front-again-except-the-names-the-apps-fix-themselves.md)
