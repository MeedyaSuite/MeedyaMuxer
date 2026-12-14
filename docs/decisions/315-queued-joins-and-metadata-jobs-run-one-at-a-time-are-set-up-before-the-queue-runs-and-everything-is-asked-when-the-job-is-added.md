# D-315 · Queued joins and metadata jobs run one at a time, are set up before the queue runs, and everything is asked when the job is added

**Date:** 2026-12-10
**Status:** in force

**Question:** How do queued joins and metadata jobs work, given D-313 (they become queueable in build 81)?
**Answer:** Applied from existing decisions and principles after an Opus plan: (1) one queue, one job at a time, in list order, whatever the kind (remux, IAMF copy, join, metadata save, automatic tag lookup); parallel running is not planned (one disk; the free-space check assumes one writer, D-142). (2) "Join Clips" stays as run-now; the Joining tab gains "Add to Queue", which asks exactly the same questions and runs the same checks, freezes the answers, reserves the output name (D-143) and clears the tab for the next join. (3) The worker re-checks everything when the job runs, so what was shown is what is approved (D-102, D-113). (4) A failure does not stop the queue; Stop puts the job back first; the after-queue action happens only after a whole queue (D-149). (5) A queued metadata save saves exactly as Save Changes does (a new copy by default, replacing only with the per-job confirmation) and fails safely if the file changed. (6) Quitting while jobs wait asks first. (7) In build 81 joins and metadata jobs are added before the queue runs; adding during a run, saving the queue across quit or crash, and reordering during a run are build 82. The hands-on "Look Up & Tag" stays immediate (needs a person, #493).
**Rules out:** running queued jobs in parallel; a queued join that skips any join protection; losing waiting jobs silently on quit.
**Where:** build 81, src/MacRemuxHelperApp.swift and a new pure rules file.
**Supersedes:** none.
**Refined by:** [D-387](387-build-85-queue-iamf-and-loudness-details-applied-from-the-principles.md) (waiting jobs come back after a quit).
**Refines:** [D-313](313-joins-and-metadata-tagging-jobs-are-queueable-and-trackable-in-the-queue-tab-like-remuxes-in-build-81.md) (its issue line points at #306, the output names issue; the queueing issue is 503).

**Refined by:** [D-400](400-the-saved-queue-keeps-file-facts-from-when-a-job-was-added-and-also-keeps-review-and-put-back-rows-and-sound-settings.md) (sound settings kept with the job; saved queue hardening).

**Issue:** [#503](https://github.com/MeedyaSuite/MeedyaMuxer/issues/503)
