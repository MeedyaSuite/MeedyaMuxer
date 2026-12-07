# D-222 · There is one shared work branch; helper branches are short-lived and deleted when merged

**Date:** 2026-12-07
**Status:** in force

**Question:** How many work-in-progress branches may the repository keep? (owner, 7 December 2026: "to prevent this in future, can we add a standing rule to the repo to only maintain a single 'work-in-progress' type branch?"; the owner chose the version where helpers may use short-lived branches.)
**Answer:** Besides `main`, `alpha`, `beta` and `release-candidate` (the channel branches, D-175), the repository keeps exactly ONE long-lived work branch, named `work`. All finished work is merged into it.
- A helper agent building a separate piece in parallel may use a short-lived branch (and worktree) off `work`. It is merged into `work` and the branch and its worktree are deleted as soon as its review passes. No helper branch lives past the end of the build it was made for.
- At the start of every session, and before every build, the branches and worktrees are listed. Anything left over is merged or deleted, or raised to the owner as a question with the exact list.
- Moving `work` into `main` and the channel branches is still the owner's approval (D-175; merges and deletions of branches need the owner's approval of the exact list).
- Releases built from `work` or a helper branch are pre-releases, as before (D-134, D-175).
**Rules out:** keeping old or finished branches "just in case" (the published pre-release tags and the git history are the archive); several long-lived feature branches; a helper branch that survives its merge; deleting a branch or worktree that has unmerged commits, or uncommitted files, without the owner's approval of the exact list.
**Where:** `docs/RELEASE_CHANNELS.md` (section "Work branches"); `docs/plans/run-plan.md` (rules).
**Supersedes:** nothing.

**Issue:** [#380](https://github.com/MeedyaSuite/MacRemuxHelper/issues/380)
**Superseded in part by:** [D-223](223-the-shared-work-branch-is-called-wip-and-is-protected-from-deletion-and-force-pushes-but-takes-direct-pushes.md) (the branch is called `wip`, not `work`, and is protected).
