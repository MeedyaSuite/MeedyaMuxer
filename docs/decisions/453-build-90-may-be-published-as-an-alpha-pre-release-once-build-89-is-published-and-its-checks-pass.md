# D-453 · Build 90 may be published as an alpha pre-release once build 89 is published and its checks pass

**Date:** 2026-12-16
**Status:** in force

**Question:** The sing-along text track (branch `b90-sing`) is finished and reviewed. May it be planned as build 90 and published without asking again, once build 89 is out? (owner, 16 December 2026, answered with the question tool: "Yes, publish 90 when checks pass")
**Answer:** Yes. After build 89 has been published (which still needs its own approval, D-444), build 90 is prepared from `b90-sing` plus anything else worthwhile. It is published as an alpha pre-release (pull request into `alpha`, merge, notarised and stapled DMG, only the DMG and its `.sha256` uploaded) once the full test suite passes and a final independent review is clean. If a check finds a serious problem, work stops and the owner is told. The owner gets the notarised test apps to try, as for every build, but publishing does not wait for a second approval.
**Rules out:** publishing build 90 before build 89 is published; publishing the Plus copy; any move beyond `alpha`; a number other than the next one in the build counter (A18); reusing this approval for build 91 or later.
**Where:** branch `b90-sing` (head 51ab026 when decided); `docs/HANDOFF.md`.
**Supersedes:** none.
**Refines:** [D-435](435-the-next-build-may-be-published-as-an-alpha-pre-release-once-its-checks-pass.md).
**Superseded in part by:** [D-458](458-build-89-is-skipped-and-never-published-build-90-carries-its-work-and-the-sing-along-work-and-is-tested-as-one.md) (build 89 is skipped, so this condition no longer applies).
