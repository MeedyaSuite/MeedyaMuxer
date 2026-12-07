# D-212 · TheTVDB credit is a caption in the list and a clickable link in the app windows, never a result row; the first result is pre-selected

**Date:** 2026-12-07
**Status:** in force

**Question:** How is TheTVDB's required credit shown without looking like a search result?
**Answer:** TheTVDB's terms (thetvdb.com/api-information, read 6 December 2026) ask for attribution with a direct link wherever its data is shown. The list of results holds only real results; the credit is one caption line under the question (`Metadata provided by TheTVDB (https://thetvdb.com)`); the clickable link is in Settings, Credits and now the Metadata tab whenever the loaded record holds TheTVDB data. The credit is still recorded in exported metadata and the Run Log. In every list the first row is pre-selected, so one result is accepted with Return.
**Rules out:** A fake last row that opens the web site; a list with nothing selected; omitting the credit.
**Where:** `choose_tvdb_result`, `choose_catalog_result`, `metadata_editor_document` in `src/remux_helper.py`; the Link in the Metadata tab in `src/MacRemuxHelperApp.swift`; `tests/test_lookup_quick_fixes.py`.
**Supersedes:** Nothing.

**Issue:** [#372](https://github.com/MeedyaSuite/MacRemuxHelper/issues/372)
