# D-523 · 'Choose MKV' (and the queue's 'Cancel and Change Format') switches Output to MKV and re-checks at once

**Date:** 2026-12-24
**Status:** in force

**Question:** When a join cannot be made in MP4 or MOV, the person picks MKV. Should that only close the box, or carry on?
**Answer:** It switches Output to MKV and re-checks at once, then carries on if all is fine, keeping the clips, trims and name. In the queue it puts the job back as MKV (owner, 24 December 2026).
**Rules out:** Making the person re-enter clips, trims or the name after choosing MKV; leaving a stopped queue job with the old format.
**Where:** Not yet implemented; see the issue named below.
**Refines:** [D-497](497-when-an-mp4-or-mov-join-would-drift-more-than-the-limit-the-person-chooses-refuse-ask-each-time-or-keep-with-a-warning.md), [D-498](498-a-queued-join-that-hits-the-sound-drift-question-is-stopped-for-review-and-the-queue-carries-on.md), which still stand for everything else.
**Supersedes:** none.
**Refined by:** [D-561](561-the-run-log-holds-a-header-a-plain-summary-and-each-line-once-and-a-failed-job-says-its-reason-in-the-status-line.md); [D-564](564-a-hole-in-the-sound-is-looked-for-in-the-join-check-only-in-tracks-that-are-used-and-a-join-that-fails-later-sends-the-same-refusal-line.md) (a hole refusal offers Use MKV)
**Related:** D-512.

**Issue:** [#686](https://github.com/MeedyaSuite/MeedyaMuxer/issues/686)
