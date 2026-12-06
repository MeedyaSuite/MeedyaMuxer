# D-095 · Release builds are notarised automatically when a profile is configured

**Date:** 2026-12-02
**Status:** in force

**Question:** The release archive was signed but never notarised, so Gatekeeper warns downloaders. How is it notarised without the repository or the assistant ever holding the Apple ID password? (coordinator's request, from the owner's other project MeedyaConverter; #196)
**Answer:** applied from the owner's principle that credentials are never exposed, read, printed or stored by the assistant, not asked. (1) `BuildApp.command` signs every program and library in the app, and the app, with the Developer ID identity, `--options runtime` (hardened runtime) and, in a release build, `--timestamp`, inside out; local builds use `--timestamp=none`; ad hoc builds have no runtime flag. It then checks that each Mach-O file and the app carry the runtime flag. No entitlements are used: the bundled MKVToolNix and its Qt Core (re-signed with the same team, so library validation holds), MediaInfo, the HDR tools and the Swift helpers were run from a hardened-runtime build and the README's smoke join passed. The FDK exclusion and the signature and checksum checks of the MKVToolNix payload before re-signing are unchanged. (2) `tools/notarize_release.zsh` runs after those checks and before the app is published. If the notarytool keychain profile named in `MEEDYA_NOTARY_PROFILE` (default `MWBMPartners-Notary`) exists (tested only with `xcrun notarytool history --keychain-profile NAME`, whose output is never shown), it zips the app with `ditto`, submits with `--wait --timeout 1800`, and on Accepted staples, validates the staple and requires `spctl --assess --type execute -vv` to say `accepted` and `source=Notarized Developer ID`; the ZIP is then made from the stapled app. On Invalid it prints the reasons from `notarytool log` and the release build fails. (3) With no profile, the build completes, prints `NOT NOTARISED: run once: xcrun notarytool store-credentials NAME --apple-id ... --team-id Y5XK559SV9` and records it. (4) The submission ID, status and spctl line are written to `MeedyaMuxer-macOS-<architecture>-notarisation.txt` beside the ZIP and printed. The owner stores the profile once; the team ID is public (from the signing identity).
**Rules out:** the builder reading, printing or storing an Apple ID password or an app-specific password; searching the keychain; repository secrets for this step; entitlements added without a measured need; a release build that says it is notarised without Gatekeeper agreeing.
**Where:** `BuildApp.command`; `tools/notarize_release.zsh`; `tests/test_notarisation.py`; README "Build and publish a GitHub release".
**Supersedes:** nothing.

**Issue:** [#196](https://github.com/MeedyaSuite/MacRemuxHelper/issues/196)

**Superseded in part by:** D-098

**Superseded in part by:** D-149
