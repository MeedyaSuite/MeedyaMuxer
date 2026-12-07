# D-281 · 3D MV-HEVC remuxing moves to the build after alpha build 74, and build 74 keeps only detect and show

**Date:** 2026-12-07
**Status:** in force

**Question:** Which 3D work goes into alpha build 74? (owner, 7 December 2026: "lets move the 3D MV-HEVC remuxing to the next build following this one.")
**Answer:** Refines D-280, which stays in force: this changes only WHEN its work packages are built. Build 74 keeps only #443 (detect a 3D file and show it; read-only; commit e6d03d8). Moved to the build after build 74: #444 (keep MV-HEVC, Dolby Vision profile 20 and the Apple stereo boxes when remuxing to MP4 or MOV), #445, #446, #447 and #448. An unfinished first attempt exists in the local scratchpad worktree `wp2-3d` (uncommitted: `src/mv_hevc_3d.py`, `tests/mv_hevc_fixtures.py`, `tests/test_mv_hevc_3d.py`, edits to `remux_helper.py` and docs). It is never committed as it stands; the next build starts from it.
**Rules out:** shipping any 3D remux change (#444 to #448) in build 74; committing the unfinished `wp2-3d` work as it stands.
**Where:** `docs/HANDOFF.md`; the issues #444 to #448; umbrella #442.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
