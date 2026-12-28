# D-473 · Issues are closed as done when their work is in a published build, and the old "on main" label is renamed "published"

**Date:** 2026-12-18
**Status:** in force

**Question:** After the full review of all issues on 18 December 2026, how should the tracker mark finished work, given that work goes to `alpha` first and builds are published as pre-releases? (owner, 18 December 2026, in chat, four approvals in answer to the review's questions)
**Answer:** An issue is closed with the `done` label once its work is in a published build; work that is only on a working branch stays open and carries `status: on a branch` ("Built on a branch, not yet in alpha"). The 118 older issues whose code shipped by build 74 and which only had a hands-on check left were closed as done, with their remaining checks listed in one comment on #196 and a "reopen if a problem shows" note on each. The label "on main (checks open)" is renamed `status: published (checks open)` (the 165 issues that carried it kept it). The unused label `fixed-on-branch` was deleted and the two stale milestones (1 and 2) were closed. Labels are not back-filled in bulk on newer issues.
**Rules out:** treating "on main" as a stage of the release path; leaving finished, published work open only because a review or hands-on check remains (that check is carried on #196 or its own issue instead).
**Where:** the GitHub tracker of MeedyaSuite/MeedyaMuxer (applied the same day; operation logs were kept outside the repository).
**Supersedes:** none.
