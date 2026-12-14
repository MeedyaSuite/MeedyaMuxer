# Security automation

This explains the automatic security checks in the repository: what each file does, which branches it runs on, what GitHub does not offer on a private Free-plan repository, and how to turn the rest on later.

**The rule behind all of it:** nothing here merges anything, and nothing pushes to `main`, `alpha`, `beta`, `release-candidate` or `wip`. Workflows only report, or open a pull request or issue for you to decide on.

## What each file does

| File | What it does | Runs when |
|---|---|---|
| `.github/dependabot.yml` | Dependabot proposes updates to the GitHub Actions the workflows use, as one grouped pull request per week per channel branch, waiting 7 days after a release before proposing it. | Mondays |
| `.github/workflows/security-scan.yml` | Four separate free checks: **gitleaks** (passwords and keys in the files or history), **semgrep** (risky Python and workflow patterns), **bandit** (Python security, medium and above), **zizmor** (unsafe settings in the workflow files themselves). | Push and pull request on the four channel branches, weekly, on demand |
| `.github/workflows/codeql.yml` | GitHub's own scanner for Python, workflows and Swift. **Skipped for now** (see below). | Same as above, but only when enabled |
| `.github/workflows/dependabot-report.yml` | Lists open Dependabot alerts and open Dependabot pull requests on each channel branch in the run's Summary page. Read-only. If GitHub refuses to show alerts it says so and still passes. | Mondays, on demand |
| `.github/workflows/forward-port-security.yml` | Dependabot security fixes always land on `main` only. When one merges, this opens a pull request copying it onto each of `alpha`, `beta` and `release-candidate` (new branch `security-forward/<channel>-<7 characters>`). If it cannot do that safely, it opens an issue with the commands to run by hand. Fixes that change workflow files always go to an issue, because GitHub does not let automatic workflows edit those. | A push to `main` |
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

- Pull requests opened by a workflow do not start other workflows by themselves. For a `security-forward/...` pull request, close and reopen it to run the checks.
- The workflow setting "Allow GitHub Actions to create and approve pull requests" must be on for the forward-port pull requests; if it is off, the workflow opens an issue instead.
- `security-scan.yml` uses a baseline file for bandit (`.bandit-baseline.json`) holding the four findings present on the wip tree, and a `.gitleaksignore` entry for one fake test key. Both are listed so they are visible, not hidden; new findings still fail the job.
- semgrep: two reviewed false alarms (an owner-only `chmod 0o700` in `src/chapter_signals.py`; a fixed-argument `swiftc` call in `tools/ocr_eval/make_set.py`) are silenced for those two files only, in two scan steps in `security-scan.yml`; every other rule and file is still checked.
- The forward-port gate treats an ungrouped Dependabot pull request as a security fix unless its title shows a major-version bump ("from 4 to 5"). A security fix that is itself a major bump is therefore missed; open the forward-port by hand then.
- None of this has run on GitHub yet; the files were checked locally only (YAML parses, zizmor, bandit, semgrep, gitleaks).
