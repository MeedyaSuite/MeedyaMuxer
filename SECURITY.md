# Security Policy

## Supported Versions

Only the newest published build is supported. Today that is a pre-release from the `alpha` branch. MeedyaMuxer is on 0.x.y, so problems are fixed by moving to the next build, not patched separately. See [docs/RELEASE_CHANNELS.md](./docs/RELEASE_CHANNELS.md).

## Reporting a Vulnerability

If you find a security problem in MeedyaMuxer, please report it privately:

1. **Do NOT put details of a security problem in a public GitHub issue.**
2. **GitHub's private form is not switched on yet** ([#773](https://github.com/MeedyaSuite/MeedyaMuxer/issues/773)). Once it is, use [the private advisory form](https://github.com/MeedyaSuite/MeedyaMuxer/security/advisories/new): it keeps the report invisible to the public while a fix is made.
3. **Until then:** the [MeedyaSuite GitHub organisation profile](https://github.com/MeedyaSuite) shows no email address at present, so open an issue that says only that you have a security matter to report, with no details, and a maintainer will arrange a private way to receive them.
4. **Include:** what the problem is, how to reproduce it, which MeedyaMuxer version or build is affected, and what harm it could do.
5. **Response time:** we aim to acknowledge reports within 48 hours and to fix critical problems within 7 days.

## Automated security checks

Pull requests and pushes to `main`, `alpha`, `beta` and `release-candidate` are checked by free tools (secret detection, Python and workflow pattern checks) and by GitHub CodeQL. GitHub Actions in this repository are pinned to exact commit versions. See [docs/security-automation.md](./docs/security-automation.md) for details.

## Scope

This policy covers the MeedyaMuxer app and its build and release scripts. It does not cover third-party tools it uses (for example ffmpeg or MKVToolNix); please report problems in those to their own projects.
