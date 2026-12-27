# Security automation

This explains the automatic security checks in the repository: what each file does, which branches it runs on, what GitHub does not offer on a private Free-plan repository, and how to turn the rest on later.

**The rule behind all of it:** nothing here merges anything, and nothing pushes to `main`, `alpha`, `beta`, `release-candidate` or `wip`. Workflows only report, or open a pull request or issue for you to decide on.

## What each file does

| File | What it does | Runs when |
|---|---|---|
| `.github/dependabot.yml` | Dependabot proposes updates to the GitHub Actions the workflows use, as one grouped pull request a week, after a 7-day wait. **Everything targets `main` only** (a `target-branch` would switch security updates off). | Mondays 06:00 London |
| `.github/workflows/security-scan.yml` | Six separate free checks: **gitleaks** (passwords and keys in the files or history), **semgrep** (risky Python and workflow patterns), **bandit** (Python security, medium and above), **zizmor** (unsafe settings in the workflow files), **actionlint** (mistakes in the workflow files; as in Go2My.Link) and **zsh -n** (syntax of the zsh scripts; NetPLAYERapp uses shellcheck, which cannot read zsh). | Push and pull request on the four channel branches, weekly, on demand |
| `.github/workflows/codeql.yml` | GitHub's own scanner for Python, workflows and Swift. **Skipped for now** (see below). | Same as above, but only when enabled |
| `.github/workflows/dependabot-report.yml` | Lists open Dependabot alerts and open Dependabot pull requests on each branch in the run's Summary page. Read-only. If GitHub refuses to show alerts it says so and still passes. | Mondays, on demand |
| `.github/workflows/backport-dependency-security.yml` | When a Dependabot pull request (or one labelled `backport`) is merged into `main` by a person, copies the change onto `alpha`, `beta` and `release-candidate` as ordinary pull requests (new branches `backport/<channel>/pr-<number>`). Never merges, never pushes to a channel branch. If it cannot (conflict, or the change edits workflow files, which the automatic token may not push) it comments and opens an issue with the commands. Same model as NetPLAYERapp. Runbook: [ci/dependency-security-multi-branch.md](ci/dependency-security-multi-branch.md). | A merged pull request into `main`, or by hand |
| `SECURITY.md` | How to report a problem privately. | n/a |

There are no npm, Cargo, pip or Swift package files, so Dependabot only watches the Actions. If one is ever added, uncomment the matching block at the bottom of `dependabot.yml`. Code copied into `third_party/` is checked by `tools/check_vendored.py` and updated by hand.

`.github/secret_scanning.yml` was not added. It only has an effect when GitHub secret scanning is on, and the sibling project's copy lists paths specific to that project.

Every action used is pinned to a full commit, with its version in a comment. Dependabot proposes newer pinned versions.

## What a private Free-plan repository does not get

- **CodeQL code scanning** (GitHub's scanner)
- **Secret scanning and push protection** (GitHub's secret finder, which blocks a push containing a key)
- **Branch protection and rulesets** (rules such as "no direct pushes to `main`")

The free tools in `security-scan.yml` cover the first two as far as free tools can. Nothing covers the third, so the "never push to a channel branch" rule rests on the owner and the agents following it.

## Three ways to get the missing features

1. **Make the repository public.** All three become free. Making it public is the owner's decision alone.
2. **Buy GitHub Advanced Security** (a paid add-on, per active committer) for the private repository. This gives CodeQL and secret scanning. Branch protection and rulesets need a paid GitHub plan, not this add-on.
3. **Keep the free tools.** Do nothing more. `security-scan.yml` keeps running.

## How to turn on CodeQL

Either route needs no file change:

1. Make the repository public, **or** buy Advanced Security and switch on code scanning in Settings > Code security.
2. If you took the second route, add a repository variable: Settings > Secrets and variables > Actions > Variables > New repository variable, name `CODEQL_ENABLED`, value `true`. (A public repository does not need the variable.)
3. The next push, pull request or Tuesday run starts the scan. Results appear under the Security tab.

## Known limits

- Pull requests opened by a workflow do not start other workflows by themselves. For a `backport/...` pull request, close and reopen it to run the checks, or add the optional `BACKPORT_TOKEN` (see the runbook).
- The workflow setting "Allow GitHub Actions to create and approve pull requests", and the labels `dependencies` and `backport`, must be set up once; the steps are in the runbook. Without the setting the workflow opens an issue instead of a pull request.
- `security-scan.yml` uses a baseline file for bandit (`.bandit-baseline.json`) holding the four findings present on the wip tree, and a `.gitleaksignore` entry for one fake test key. Both are listed so they are visible, not hidden; new findings still fail the job.
- semgrep: two reviewed false alarms (an owner-only `chmod 0o700` in `src/chapter_signals.py`; a fixed-argument `swiftc` call in `tools/ocr_eval/make_set.py`) are silenced for those two files only, in two scan steps in `security-scan.yml`; every other rule and file is still checked.
- Any merged Dependabot pull request into `main` is backported, including major-version bumps (the owner's NetPLAYERapp rule), so every channel stays in step.
- None of this has run on GitHub yet; the files were checked locally only (YAML parses, zizmor, bandit, semgrep, gitleaks).
