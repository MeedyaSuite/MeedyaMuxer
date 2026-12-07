# D-255 · The media file wins over its .meedyameta entry for what it holds, the entry fills gaps, and differences are shown and never overwritten silently

**Date:** 2026-12-07
**Status:** in force

**Question:** When the media file and its `.meedyameta` entry hold different values, which one is used? (plan item S3)
**Answer:** Applied from specs D-013 and "change nothing when unsure", not asked. For anything the media file holds, the media file wins by default; the entry fills in only what the media does not or cannot hold; when both hold a value and they differ, both are kept and the difference is shown with both values, and nothing is overwritten in either direction without the person choosing. A setting, off by default, "Prefer the .meedyameta file when values differ", serves people who curate in the sidecar. Still true with full-copy entries (D-249): the entry duplicates what the media holds, and the comparison is how a difference is found. Never lose the only good copy.
**Rules out:** silently overwriting the media file's tags from the sidecar or the sidecar from the media; trusting the sidecar over the file by default.
**Where:** `docs/specs/meedyameta.md` section 18; not built yet ([#411](https://github.com/MeedyaSuite/MacRemuxHelper/issues/411), [#412](https://github.com/MeedyaSuite/MacRemuxHelper/issues/412)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
