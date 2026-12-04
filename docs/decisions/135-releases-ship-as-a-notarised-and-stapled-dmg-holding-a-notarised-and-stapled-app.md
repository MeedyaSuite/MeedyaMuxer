# D-135 · Releases ship as a notarised and stapled DMG holding a notarised and stapled app

**Date:** 2026-12-03
**Status:** in force

**Question:** How are macOS releases distributed? (owner requirement, 3 December 2026: as a DMG, as MeedyaDL does, with both the DMG and the app inside it notarised)
**Answer:** Owner requirement of 3 December 2026. After the app is signed, notarised and stapled, `tools/make_dmg.zsh` builds a read-only compressed DMG (volume name `MeedyaMuxer <version>`, holding `MeedyaMuxer.app` and an Applications link) from the STAPLED app, signs it with the same Developer ID Application identity, submits the DMG to Apple (`notarytool --wait`, same keychain profile logic as the app), staples it, and checks it with Gatekeeper. It then mounts the DMG read-only in a scratch folder and checks the app inside (signature, stapled ticket, Gatekeeper says Notarized Developer ID, version and build ID, `ImagePrepare` present). The DMG `MeedyaMuxer-<version>-build<N>-macOS-<arch>.dmg` and its `.sha256` file are the assets published on the GitHub pre-release (D-134 otherwise unchanged). The ZIP stays a local build artefact only and is not published. The notarisation record file is not published (the owner has been asked whether to remove it from the existing release; nothing was deleted). A DMG whose profile is missing is built but marked NOT NOTARISED and is never published. The test switch `MEEDYA_DMG_TEST_SKIP_NOTARISATION` (tests only) is refused when `--release` is used. First DMG: build 68, made from the notarised app on 3 December 2026.
**Rules out:** publishing the ZIP as a release asset; publishing a DMG that is not notarised and stapled; making the DMG from an app that is not stapled; skipping DMG notarisation in a release build.
**Where:** `tools/make_dmg.zsh`, called by `BuildApp.command --release`; `tests/test_dmg.py`; README "Build and publish a GitHub release"; `docs/plans/run-plan.md` section 7.
**Supersedes:** nothing.

**Superseded in part by:** D-145
