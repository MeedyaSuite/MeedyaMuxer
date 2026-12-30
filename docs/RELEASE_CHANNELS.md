# Release channels

Set by the owner on 6 December 2026 (decisions [D-175](decisions/175-main-is-published-as-a-full-public-release-by-default-and-alpha-beta-release-candidate-and-working-branches-as-pre-releases.md) and [D-176](decisions/176-alpha-beta-and-release-candidate-are-created-from-main-and-a-build-moves-between-them-only-by-an-ordinary-merge-the-owner-approves.md); issue #328).

## What each branch publishes

| Branch the build's commit is on | GitHub release | Tag |
|---|---|---|
| `main` | full release, marked latest (the default) | `v<version>-build<N>` |
| `alpha` | pre-release | `v<version>-build<N>-alpha` |
| `beta` | pre-release | `v<version>-build<N>-beta` |
| `release-candidate` | pre-release | `v<version>-build<N>-rc` |
| any other working branch | pre-release (D-134) | `v<version>-build<N>` |

The suffix on the channel tags stops a clash if the same version and build are published from another branch. A tag that exists is never reused: build the next number.

## What the branches are for

`alpha`, `beta` and `release-candidate` were created from `main` (all at `a6f2cfd` on 6 December 2026). `alpha` is first testing, `beta` is wider testing, `release-candidate` is the build about to become the release. Work moves forward only, by fast-forward or an ordinary merge, one step at a time: working branch, `alpha`, `beta`, `release-candidate`, `main`. No rebase and no force-push. Every merge or push to these branches and to `main` is approved by the owner each time.

## Publishing

1. Build with `./BuildApp.command --release` from a clean, pushed commit on the branch. The app and the DMG must both be notarised and stapled; a NOT NOTARISED build is never published.
2. Run the build's checks (run plan section 7). Write plain-English notes: what is new, the checks run, what was not tested, the source commit.
3. `tools/publish_release.zsh --dmg <dmg> --notes <notes> --commit <full sha> --checks-passed --dry-run` shows the channel, the tag and the exact `gh release create` command and creates nothing. Run it without `--dry-run` to publish.
4. The script uploads only the DMG and its `.sha256` file, then downloads the DMG again and compares its SHA-256.

Deleting releases or tags still needs the owner.

## Internal test builds

Internal test builds are made with `tools/make_test_build.zsh`. They go to `build/test/`, are notarised, and are never published (D-383).

## Work branches

Besides main, alpha, beta and release-candidate there is one long-lived work branch, `wip`; helper branches are short-lived and deleted with their worktrees as soon as they are merged (D-222, D-223, #380, #381). List branches and worktrees at the start of every session and before every build.
