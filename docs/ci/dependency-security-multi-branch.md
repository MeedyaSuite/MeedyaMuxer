# Dependency and security updates across all four branches

**At present the backport workflow fails to start ([#765](https://github.com/MeedyaSuite/MeedyaMuxer/issues/765)): copy updates merged into `main` to the other branches by hand.**

How updates to the tools the workflows use reach all four long-lived branches (`main`, `alpha`, `beta`, `release-candidate`), even though Dependabot can only raise security fixes against `main`. This is the same model as another MeedyaSuite repository.

Files: [`.github/dependabot.yml`](../../.github/dependabot.yml) and [`.github/workflows/backport-dependency-security.yml`](../../.github/workflows/backport-dependency-security.yml). The wider picture is in [security-automation.md](../security-automation.md).

## The limit this works around

GitHub only ever raises Dependabot **security** updates against the repository's default branch, `main`. Giving a `dependabot.yml` entry a `target-branch` also **switches security updates off** for that entry. So `dependabot.yml` has no `target-branch` lines: all Dependabot work goes to `main`, and a workflow copies each merged update onto the other three branches.

## The flow

1. Dependabot opens a pull request against `main` (weekly on Monday at 06:00 London time, grouped, after a 7-day wait; security fixes come straight away).
2. **A person reviews and merges it into `main`.** Nothing merges automatically.
3. The `backport-dependency-security` workflow starts. It copies the merged change onto each of `alpha`, `beta` and `release-candidate` and opens one ordinary pull request per branch (from a new branch `backport/<channel>/pr-<number>`).
4. **A person reviews and merges each of those.** The workflow never merges and never pushes to `main`, `alpha`, `beta`, `release-candidate` or `wip`.

## What starts a backport

A pull request merged into `main` that either was written by `dependabot[bot]`, or carried the `backport` label **at the moment it was merged**. A label added afterwards does not start it; use the by-hand route below. To backport your own change, add `backport` before merging.

## When it cannot do it itself

It writes one comment on the source pull request and opens one issue, each with the exact commands, when:

- the change does not apply cleanly to a branch (a conflict);
- the change edits files under `.github/workflows/` (an update to a GitHub Action does). GitHub never lets the automatic token push those. A `BACKPORT_TOKEN` with the "Workflows" permission can; without it the workflow goes straight to the issue;
- GitHub refuses the push, or refuses to open the pull request.

The run itself still ends green. If a branch already has the change, it is skipped.

## Running it by hand

Actions > backport-dependency-security > Run workflow, and give the number of the already-merged pull request (it must have targeted `main`). Or:

```bash
gh workflow run backport-dependency-security.yml -f pr_number=<N>
```

## One-time setup (web pages, once)

1. Settings > Code security: switch on the dependency graph, Dependabot alerts and Dependabot security updates. `dependabot.yml` does nothing until they are on.
2. Create the two labels, because Dependabot and the workflow silently skip labels that do not exist: `dependencies` and `backport` (optionally `security`), under Issues > Labels > New label.
3. Settings > Actions > General > Workflow permissions: tick **Allow GitHub Actions to create and approve pull requests**. Without it, the workflow opens an issue instead of a pull request.
4. Optional: add a repository secret `BACKPORT_TOKEN` (a fine-grained token limited to this repository with contents, pull requests and issues write, plus Workflows write if you want workflow-file updates copied too). Add it only through Settings > Secrets and variables > Actions on the web; never type it into a command or a chat. Without it everything still works, but the backport pull requests start with no checks: close and reopen one to run them. If you ever let Dependabot merge its own pull requests, add the same secret under the **Dependabot** secrets list too.
5. If branch rules are added later (they need a paid plan or a public repository), make sure they allow the workflow to create `backport/*` branches and open pull requests.

## Good to know

- Copying depends on how the pull request was merged: a merge commit is copied with `-m 1` (the whole pull request as one change); a squash merge as its single commit; a rebase merge as the whole run of commits.
- Safe to run twice: an open backport pull request is skipped, and a leftover half-finished `backport/*` branch is deleted and recreated (never force-pushed).
- No loops: the workflow only reacts to pull requests that target `main`, and its own pull requests target the other three branches.
- It uses `pull_request_target`, so it runs the copy of the workflow on `main`. It never checks out or runs the pull request's own code, and pull request titles only reach scripts as environment variables.
