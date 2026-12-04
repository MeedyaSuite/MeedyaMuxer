# D-137 · `build/release/` in the main checkout holds only the newest build; GitHub pre-releases are the archive

**Date:** 2026-12-04
**Status:** in force

**Question:** Do older builds still have to be kept in `build/release/` of the main checkout? (owner answer, 4 December 2026: "write the new builds to build/release/ as before; we do not need to keep copies of old versions going forward now that each build is pushed to GitHub as a pre-release")
**Answer:** The folder `build/release/` of the main checkout (`.../MeedyaSuite/MacRemuxHelper/build/release/`, not tracked by Git) holds only the NEWEST build: the app, the DMG and its `.sha256` file, and the local ZIP and local notarisation record (the last two are not published, D-135). When a new build is copied in, the older build's files in that folder are replaced, not moved into `previous-<version>-<build>/` folders. The archive of older builds is the set of GitHub pre-releases (D-134). The `previous-*` folders that already exist are left untouched until the owner agrees to delete them; nothing is deleted by this decision. No code made `previous-*` folders (it was a manual step of the release procedure), so none was removed; the procedure text in the run plan, the resume guide, the README and the handoff is changed.
**Rules out:** archiving old builds in `previous-*` folders from now on; deleting the existing `previous-*` folders without the owner agreeing; treating `build/release/` as the archive.
**Where:** `docs/plans/run-plan.md` (rule 8 and section 7 step 5); `docs/plans/resume-guide.md` (release procedure); `README.md` (Build and publish a GitHub release); `docs/HANDOFF.md`.
**Supersedes:** nothing.
**Superseded in part by:** [D-138](138-the-previous-build-in-build-release-is-replaced-only-after-it-is-published-or-the-owner-agreed-to-discard-it.md) (the older build is replaced only after it is published or the owner agreed to discard it).
