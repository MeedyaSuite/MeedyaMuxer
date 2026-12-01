# D-050 · Hidden lead-in is not the fixed method for MP4 and MOV

**Date:** 2026-12-01
**Status:** in force

**Question:** do MP4 and MOV joins always use hidden lead-in frames?
**Answer:** no. The container standards support them and so does Apple, but not every player does. The app supports several methods and chooses the best one for each case, taking account of where the trim or join points fall relative to keyframes, the output container and format, and similar circumstances. In the owner's words: "this is about giving and supporting various methodologies".
**Rules out:** a design that gives every MP4 or MOV cut between keyframes a hidden lead-in by rule, as `docs/plans/exact-starts.md` did.
**Where:** not complete; the plan is being corrected.
**Supersedes:** nothing. It clarifies D-038 and D-040.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)
