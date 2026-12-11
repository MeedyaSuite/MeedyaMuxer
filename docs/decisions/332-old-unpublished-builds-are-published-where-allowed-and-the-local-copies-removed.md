# D-332 · Old builds are published where allowed, and published local copies removed

**Date:** 2026-12-11
**Status:** in force

**Question:** What happens to the old builds in `build/previous/`?
**Answer:** Publish 65, 66 and 67 to the private repository as pre-releases ("65, 66 and 67"), keep those that cannot or will not be published ("Keep those four": 30, 31, 42, 54) and delete local copies of published ones.
**Done:** 66 and 67 published on 11 December as `v0.20.0-build66` and `v0.21.0-build67`; local 66, 67, 74, 75 and the notes for 73 to 76 deleted. 65 was refused by Apple's notarisation (built without the hardened runtime), so it is unpublished and kept. 30, 42 and 54 contain the FDK encoder and must never be published (D-117).
**Rules out:** re-signing an old build to publish it, without a new decision.
**Where:** `build/previous/` (keeps 30, 31, 42, 54, 65).
**Supersedes:** none.
