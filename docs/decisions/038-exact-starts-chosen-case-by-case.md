# D-038 · Sections may start on any frame, by the method best supported for the output

**Date:** 2026-12-01
**Status:** in force

**Question:** which approach should let a joined section start on any frame without losing quality?
**Answer:** both. The owner: the app should choose the most appropriate and supported option for the target output format, so a method that the format allows but common players do not support may not be the best; cuts on keyframes need neither; the choice is made case by case; document it well.
**Rules out:** lossy re-encoding; re-encoding a whole file; using a method that common players for that output cannot play.
**Where:** not yet built.
**Supersedes:** D-002, in part: pictures between a chosen start and the next keyframe may be re-compressed losslessly where that is the best supported method. Lossy video re-encoding stays ruled out.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)
