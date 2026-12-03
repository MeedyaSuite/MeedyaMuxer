# D-023 · Builds are signed with the Developer ID certificate

**Date:** 2026-11-30
**Status:** in force

**Question:** may the build sign the app with a certificate so macOS remembers Keychain permission across updates?
**Answer:** yes, the owner's Developer ID Application certificate. The owner also stated that migrations should happen only once.
**Rules out:** ad hoc signing where that certificate is available; reading old Keychain names after they have been moved.
**Where:** `BuildApp.command`, `src/CatalogSettings.swift`.
**Supersedes:** nothing.

**Issue:** [#56](https://github.com/MeedyaSuite/MacRemuxHelper/issues/56)
