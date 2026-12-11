# D-339 · Build 83 also gets a bundled-tools Credits section and a Plus-build FDK line

**Date:** 2026-12-11
**Status:** in force

**Question:** Should the Credits page name the bundled tools and, in the private Plus build, the FDK AAC encoder, and may that go into build 83?
**Answer:** Yes, and include it in build 83. The Credits page gets a "Bundled tools" section (licence and notices folder for each tool). An extra clearly marked FDK AAC line shows only when the FDK encoder file is really in the app, so the standard build never shows it. Owner's words: "if so include that also in build 83".
**Rules out:** showing the FDK line in a build without the encoder; leaving the Plus build's FDK use unmentioned on screen.
**Where:** `src/CatalogSettings.swift` (Credits page); build 83.
**Refines:** [D-338](338-build-83-is-the-suggest-chapters-screen-and-may-be-published-once-all-tests-and-reviews-pass.md) (adds this item to build 83; the publish approval is unchanged). Also follows [D-333](333-every-build-also-makes-a-private-meedyamuxer-plus-copy-that-is-never-published.md).
**Supersedes:** none.
