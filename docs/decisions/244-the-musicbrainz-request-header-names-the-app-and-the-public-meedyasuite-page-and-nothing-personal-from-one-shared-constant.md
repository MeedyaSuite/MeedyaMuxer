# D-244 · The MusicBrainz request header names the app and the public MeedyaSuite page, nothing personal, from one shared constant

**Date:** 2026-12-07
**Status:** in force

**Question:** MusicBrainz requires every request to say which app is calling and how to contact its makers. What should that text hold? (#391, plan question Q3)
**Answer:** the owner decided on 7 December 2026: the header is `MeedyaMuxer/<version> ( https://github.com/MeedyaSuite )`, the public page of the MeedyaSuite organisation. It contains the app name, its version (and build) and that web address and nothing else: no personal name, e-mail address, machine name or file path. It is built in exactly one place, one constant in the worker, and an audit test fails if a User-Agent is typed anywhere else or is blank or the library default. The default `Python-urllib` agent is never used, because MusicBrainz throttles anonymous agents.
**Rules out:** a personal contact in the header; a different header text in any other file; a blank or default agent; a header typed as text in two places.
**Where:** `src/music_catalog.py` (`USER_AGENT`, built from the app version); `tools/audit-checks/check_user_agent.py`; `tests/test_music_catalog.py`.
**Supersedes:** nothing.

**Issue:** [#391](https://github.com/MeedyaSuite/MacRemuxHelper/issues/391)
