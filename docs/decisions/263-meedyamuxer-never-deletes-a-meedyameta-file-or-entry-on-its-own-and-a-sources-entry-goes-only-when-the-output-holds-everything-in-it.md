# D-263 · MeedyaMuxer never deletes a .meedyameta file or entry on its own, and a source's entry goes only when the output holds everything in it

**Date:** 2026-12-07
**Status:** in force

**Question:** What happens to a sidecar when MeedyaMuxer moves the source to the Trash, or when an entry is stale? (plan item S11, adapted to D-248)
**Answer:** Applied from "never lose the only good copy", not asked. MeedyaMuxer never deletes a `.meedyameta` file or entry on its own. When the person's "move the source to the Trash" setting moves a source, that source's entry is removed only when everything in it is held by the output file or the output's entry; otherwise it stays and the Run Log says why. Other media files' entries are never touched. The manifest itself goes to the Trash (never a permanent delete) only when it then holds no entry. Stale entries are removed only by the person.
**Rules out:** deleting a sidecar or entry that holds anything not kept elsewhere; deleting rather than moving to the Trash; removing another media file's entry.
**Where:** `docs/specs/meedyameta.md` sections 6.4 and 18; not built yet ([#413](https://github.com/MeedyaSuite/MacRemuxHelper/issues/413)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
