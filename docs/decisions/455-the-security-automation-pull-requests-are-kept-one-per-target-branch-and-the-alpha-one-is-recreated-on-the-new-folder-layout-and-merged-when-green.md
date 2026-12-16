# D-455 · The security automation pull requests stay one per target branch; the alpha one is recreated on the new folder layout; they are merged one at a time when green

**Date:** 2026-12-16
**Status:** in force

**Question:** Four open pull requests (#572 main, #573 alpha, #574 beta, #575 release-candidate) add the Dependabot, secret-scan, Bandit and CodeQL setup. May they be closed and recreated against the new folder layout, still one per branch? (owner, 16 December 2026, answered with the question tool: "Yes, close and recreate them, then monitor the new security PR checks and CIs and fix any issues found. Once all green, only trigger the merge of the PRs when appropriate based on the work we're doing here (again, one PR per target branch, to minimise conflicts and PR merge race conditions)")
**Answer:** Yes, with this refinement found by looking at the pull requests: only the alpha one depends on the folder layout (its Bandit baseline lists every source file by path), and alpha is the only branch that gets the new layout with build 89. So #573 is closed and recreated from the new layout once build 89 has been merged into `alpha`; #572, #574 and #575 are correct for their branches' current layout and are kept (closing them would change nothing). The checks and CI of every one of them are watched and any problem is fixed. They are merged one at a time, each after the previous one has finished and its post-merge checks are green, at a moment that does not disturb a release in progress. The owner delegated the timing of these merges.
**Rules out:** one pull request per package or per alert (A19, D-406); merging two of them at the same time; merging the alpha one before build 89 is on `alpha`; merging anything beyond these four pull requests under this decision.
**Where:** pull requests #572 to #575; branch `security-config`; `docs/security-automation.md`.
**Supersedes:** none.
**Refines:** [D-406](406-dependency-and-security-updates-arrive-as-one-grouped-pull-request-per-target-so-they-cannot-race-each-other-at-merge-time-a-standing-rule-for-every-repository.md).
