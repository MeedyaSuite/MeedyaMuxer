# D-021 · A single added file reaches Properties

**Date:** 2026-11-30
**Status:** in force

**Question:** should a file added in Remuxing or Joining have to be opened again in Properties?
**Answer:** no. The owner asked that a file added in Remuxing, or a single file in Joining, is also used in Properties, and asked for other small interface improvements. The assistant chose: the file is read when the tab is next opened, not at once; Metadata follows the same rule but never replaces unsaved edits; adding several files at once changes nothing, and a right-click on any listed file opens it in either tab.
**Rules out:** opening the same file a second time to inspect it.
**Where:** `src/MacRemuxHelperApp.swift`.
**Supersedes:** nothing.

**Issue:** [#54](https://github.com/MeedyaSuite/MacRemuxHelper/issues/54)
