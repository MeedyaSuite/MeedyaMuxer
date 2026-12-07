# D-176 · `alpha`, `beta` and `release-candidate` are created from `main`; a build moves between them only by an ordinary merge the owner approves

**Date:** 2026-12-06
**Status:** in force

**Question:** What are the branches `alpha`, `beta` and `release-candidate` for, and how does work reach them and `main`? (owner, 6 December 2026: pre-release builds from `alpha`, `release-candidate` and `beta`, each created from `main`; see D-175)
**Answer:** The three branches exist on origin, created from `main` (all at `a6f2cfd` on 6 December 2026). Roles, from earliest to latest: `alpha` (first testing of new work), `beta` (wider testing), `release-candidate` (the build that is about to become the release). `main` is the released line. Work moves FORWARD only, by a fast-forward or an ordinary merge (no rebase, no force-push, no history rewriting): from a working branch to `alpha`, from `alpha` to `beta`, from `beta` to `release-candidate`, from `release-candidate` to `main`; a fix found late may also be merged from `main` into any channel branch to keep it current. Every such merge, and every push to these branches or to `main`, is approved by the owner each time (the standing rule that PRs, merges and pushes to protected branches are reserved). Each channel branch is published by `tools/publish_release.zsh` as in D-175.
**Rules out:** pushing straight to `alpha`, `beta`, `release-candidate` or `main` without the owner's approval; a force-push or rebase on them; moving a build backwards by rewriting a branch; a build that skips the owner's approval because it is "only alpha".
**Where:** `docs/RELEASE_CHANNELS.md`; the branches on origin (created 6 December 2026).
**Supersedes:** nothing.

**Issue:** [#328](https://github.com/MeedyaSuite/MacRemuxHelper/issues/328)
