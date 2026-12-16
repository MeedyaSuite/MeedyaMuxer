# D-407 · The chapter-analysis cache key also samples the middle of a large file, and the path and the modified time stay out of it

**Date:** 2026-12-14
**Status:** in force

**Question:** The saved chapter analysis of a file is found again by a key built from the file's size and a fingerprint that reads only its first and last 4 MiB. Should the key also take the file's path and modified time, so a same-size file edited only in its middle is not mistaken for the old one?
**Answer:** Applied from the owner's principles and from D-348 and D-254, which it keeps (the owner may veto). The path and the modified time stay out of the key: a copied or moved file still finds its results (D-348), and the modified time is never decisive (D-254). Instead, for a file bigger than 8 MiB, the key also includes a SHA-256 of 16 blocks of 64 KiB (about 1 MiB) spread evenly through the part the fingerprint does not read. A file of 8 MiB or less is read whole by the fingerprint, so its key does not change. The `.meedyameta` fingerprint is part of the file format and is not changed. Old cache entries are simply no longer found and age out of the 20-entry cache; nothing is deleted by hand. Limit: an edit that misses every sampled block still reuses the old analysis.
**Rules out:** putting the path or the modified time in the key; changing the `sha256-ht4m` fingerprint; reading the whole of a large file to build the key.
**Where:** `src/chapter_signals.py` (`cache_key`, `_middle_samples`); `tests/test_chapter_signals.py`. Issue #566.
**Refines:** [D-348](348-chapter-analysis-is-kept-in-the-meedyameta-file-as-an-opaque-payload-that-only-meedyasuite-products-read.md).
