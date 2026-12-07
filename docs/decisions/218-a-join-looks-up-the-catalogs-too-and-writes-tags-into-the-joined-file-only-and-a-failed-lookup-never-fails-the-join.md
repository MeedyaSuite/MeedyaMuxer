# D-218 · A join looks up the catalogs too (off by default), writes tags into the joined file only, and a failed lookup never fails the join

**Date:** 2026-12-07
**Status:** in force

**Question:** Should a joined file be tagged from the catalogs like a remuxed one, and what is written?
**Answer:** Yes, when the person switches **Look Up Catalog Metadata** on for joins (one switch, shown in Settings under Joining and beside Output in the Joining tab; off by default, as for remuxing, so no Keychain is read for a join unless it is on, #56). After the joined file has passed its checks and before it is published, the same automatic lookup as every other job runs on the first clip's file name and then the joined file's own tags, with the same Settings choices, including what happens when it is not sure (D-215). Only embedded tags are written, by the same writer the Metadata tab uses, which checks that the picture and sound packets are unchanged. No sidecar files, NFO or artwork are made for a join; that is a follow-up issue. A lookup or a write that fails, finds nothing, or is not sure under Hold or Skip never fails the join: the checked, untagged file is published and the Run Log says why. A request to stop is never swallowed. A file held for review is listed under Needs review with the finished joined file's path.
**Rules out:** a join that fails because a catalog was down; sidecars or artwork for joins in this package; reading the Keychain for a join with the switch off; tagging a join the person did not ask to look up.
**Where:** `tag_joined_file`, `run_join_job` in `src/remux_helper.py`; `JoinLookup`, `CatalogNeed` and the Joining tab in `src/MacRemuxHelperApp.swift`; `src/CatalogSettings.swift`; `tests/test_join_lookup.py`.
**Supersedes:** Nothing.

**Issue:** [#370](https://github.com/MeedyaSuite/MacRemuxHelper/issues/370)
