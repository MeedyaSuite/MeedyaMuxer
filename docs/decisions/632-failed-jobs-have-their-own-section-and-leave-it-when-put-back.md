# D-632 · Failed jobs have their own section, and leave it when put back

**Date:** 2027-01-01
**Status:** in force

**Question:** After two of four queued joins failed, putting one back made the other seem to vanish. How should failed jobs be listed?
**Answer:** Failed jobs are in their own Failed Jobs section at the top of the Queue list. A job that is put back loses its failed row. Clear Finished leaves failed jobs; Clear Failed forgets them. A refused Put Back says why in a window. Applied from the owner's report and principles; the owner may change it.
**Rules out:** failed rows below the waiting list, a stale failed row for a job that is waiting again, and one button clearing both kinds. No "Put All Back" button for now.
**Implemented in:** `src/apple/QueueProgress.swift` (`FinishedRows`), `src/apple/QueuePane.swift`, `src/apple/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.
**Related:** D-247, D-378 (here, Clear Finished no longer forgets failed jobs), D-527.
**Issue:** #802
