# D-223 · The shared work branch is called `wip` and is protected from deletion and force-pushes, but takes direct pushes

**Date:** 2026-12-07
**Status:** in force

**Question:** What is the one long-lived work branch called, and how is it protected? (owner, 7 December 2026: "Can the long lived working branch be 'work-in-progress' or even 'wip', and add that to the branch protections so it doesnt get auto-removed, but allows direct pushing to it.")
**Answer:** The branch is `wip`. On GitHub it carries branch protection that forbids deleting it and forbids force-pushes, and nothing else: no pull request and no review is required, so work is pushed straight to it. Everything else in D-222 stands (helper branches are short-lived and deleted when merged; the listing at the start of every session; owner approval for merges into `main` and for deletions).
**Rules out:** a branch named `work`; requiring a pull request to change `wip`; leaving `wip` open to deletion or force-push.
**Where:** GitHub branch protection for `wip` (repository settings); `docs/RELEASE_CHANNELS.md` (section "Work branches"); `docs/plans/run-plan.md` (rule 8a).
**Supersedes in part:** [D-222](222-there-is-one-shared-work-branch-and-helper-branches-are-short-lived-and-deleted-when-merged.md): only the name `work`.

**Issue:** [#381](https://github.com/MeedyaSuite/MacRemuxHelper/issues/381)
