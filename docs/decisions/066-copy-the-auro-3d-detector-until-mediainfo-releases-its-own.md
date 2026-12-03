# D-066 · Copy the Auro-3D detection code now; use MediaInfo's once released

**Date:** 2026-12-01
**Status:** in force

**Question:** how should MeedyaMuxer detect Auro-3D (extra height-speaker sound hidden inside a lossless track) automatically? The free detector planned for D-051 is MIT-licensed, but its source shows signs it was worked out by taking apart Auro's own decoder, so the licence may not truly cover it. MediaInfo has merged similar detection that is not yet released.
**Answer:** the owner: "Copy the code now, whilst we wait for MediaInfo, at which point we use their implementation". The question stated that copying carries the risk of an objection from Auro's owners.
**Rules out:** waiting for MediaInfo before offering detection; keeping the copied code once a released MediaInfo detects the same cases; copying it without crediting both authors and keeping their licence notices.
**Where:** not built yet; item A1 in `docs/plans/run-plan.md`.
**Supersedes:** nothing.

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
