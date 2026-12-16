# D-430 · The FFmpeg source offer on the Credits page links to the official FFmpeg website, with no contact address

**Date:** 2026-12-15
**Status:** in force

**Question:** What contact address and wording should the Credits page give for getting the FFmpeg source code?
**Answer:** Owner's direction, 15 December 2026: give the official FFmpeg link. The page now ends the FFmpeg offer with "You can get that source code from the official FFmpeg website: https://ffmpeg.org/download.html#releases". No contact address and no "three years" wording is used, because our FFmpeg is the unmodified upstream release.
**Rules out:** a request-by-contact written offer; a contact address on the Credits page. If we ever patch FFmpeg, that patch must be published too (D-421) and this decision is revisited.
**Where:** `src/CatalogSettings.swift` (`ffmpegWrittenOffer`), `tests/test_tool_fetch.py`.
**Refines:** D-421 (the written offer part).
**Supersedes:** none.
