# D-051 · Auro-3D is detected automatically, with a manual override

**Date:** 2026-12-01
**Status:** in force

**Question:** is the Auro-3D tick box on each Joining clip needed, or can the app detect Auro-3D?
**Answer:** the app detects it itself and protects what it finds. The tick box goes; each clip shows "Auro-3D detected" when found, and a right-click choice "Treat as Auro-3D" stays for anything detection misses. The owner's concern: relying on a person to select it, and to know when to, is risky. MediaInfo 26.10, which the app ships, does not detect it.
**Rules out:** relying on a person to mark Auro-3D audio, and removing every manual way to protect a track.
**Where:** not built yet; `docs/plans/run-plan.md`.
**Supersedes:** D-012, in part: the tick box for unlabelled tracks. Name detection and the protection itself stand.

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
