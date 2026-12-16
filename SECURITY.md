# Security Policy

## Supported Versions

MeedyaMuxer is on 0.x.y, so only the newest build on the `main` branch (the full release) is supported. Builds from the `alpha`, `beta` and `release-candidate` branches are pre-releases for testing and are fixed by moving to the next build, not patched separately. See [docs/RELEASE_CHANNELS.md](./docs/RELEASE_CHANNELS.md).

## Reporting a Vulnerability

If you find a security problem in MeedyaMuxer, please report it privately:

1. **Do NOT open a public GitHub issue** for a security problem.
2. **Preferred: GitHub Private Vulnerability Reporting.** Submit a report using [the private advisory form](https://github.com/MeedyaSuite/MeedyaMuxer/security/advisories/new). This keeps the report invisible to the public and lets us work on a fix in private. (The form only appears once the repository has this feature switched on; while the repository is private, use the next route.)
3. **Alternative: email.** Send details to the repository maintainers using the email address on the [MeedyaSuite GitHub organisation profile](https://github.com/MeedyaSuite).
4. **Include:** what the problem is, how to reproduce it, which MeedyaMuxer version or build is affected, and what harm it could do.
5. **Response time:** we aim to acknowledge reports within 48 hours and to fix critical problems within 7 days.

## Automated security checks

Pull requests and pushes to `main`, `alpha`, `beta` and `release-candidate` are checked by free tools (secret detection, Python and workflow pattern checks) and, once the repository is public, by GitHub CodeQL. GitHub Actions in this repository are pinned to exact commit versions. See [docs/security-automation.md](./docs/security-automation.md) for details.

## Scope

This policy covers the MeedyaMuxer app and its build and release scripts. It does not cover third-party tools it uses (for example ffmpeg or MKVToolNix); please report problems in those to their own projects.
