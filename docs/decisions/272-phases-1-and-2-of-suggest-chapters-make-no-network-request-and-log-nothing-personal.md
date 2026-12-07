# D-272 · Phases 1 and 2 of Suggest Chapters make no network request and log nothing personal

**Date:** 2026-12-07
**Status:** in force

**Question:** May chapter suggestion send anything off the Mac or write names, titles or file content to the log? (#294)
**Answer:** No. No sound, picture, signature, transcript or title leaves the Mac. A new Python module may not import a network library (or load one from text), a new Swift helper may not use `URLSession`, `NWConnection` or `Network`, and a whole analysis and suggestion must run with every connection made to fail; a test checks all three. The Run Log says counts and settings only. Temporary working folders are private (owner-only) and removed on success, failure and Stop. The cache holds numbers only (a grey signature is 144 numbers). Applied from the owner's brief for #294 and the plan's privacy section; not asked.
**Rules out:** any network use in phases 1 and 2; names, titles or file content in logs, caches or crash text.
**Where:** `tests/test_chapter_suggest_local_only.py` checks the modules, the fixtures, `src/ChapterWorkerStream.swift` and a whole run; `src/chapter_signals.py` keeps its working folders owner-only.
**Supersedes:** nothing.

**Issue:** [#294](https://github.com/MeedyaSuite/MacRemuxHelper/issues/294)
