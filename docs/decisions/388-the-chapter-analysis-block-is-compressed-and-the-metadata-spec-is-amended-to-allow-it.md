# D-388 · The chapter-analysis block is compressed and sealed, and the .meedyameta spec is amended to allow it

**Date:** 2026-12-13
**Status:** in force

**Question:** The .meedyameta spec (section 23) says "no compression inside the format", but D-348 asks for a compressed, MeedyaSuite-only block for the chapter-analysis summary. How do the two fit?
**Answer:** Applied from D-348 (the owner's later and more specific decision); the owner may veto. The spec is amended: a new section 13.5 allows one suite-written extension, `com.meedyasuite.analysis`, holding a block (magic, version, key id, random bytes, length, compressed and scrambled data, then a keyed check over all of it). Section 23 is changed to say the format itself has no compression except inside this one block. Readers that do not know the key keep it untouched (D-253). The block holds only numbers about pictures and sound (no paths, names, languages, tags or tool version text). It is limited to 256 KiB; a reader stops unpacking at 4 MiB. The honest wording in the spec: it is compressed, scrambled with a key built into MeedyaSuite products and sealed with a keyed check; it stops other programs and casual readers making sense of it and shows damage or editing; it is not encryption; a block that passes its check is still treated as untrusted (D-257). A block that cannot be used (newer version, unknown key, failed check, another file) is ignored and kept, never deleted.
**Rules out:** calling the block secure or encrypted; free text, paths or personal data inside it; deleting or overwriting a block this version cannot read.
**Where:** `docs/specs/meedyameta.md` (13.2, 13.5, 18.3, 20, 23), MeedyaSuite-core, `src/chapter_summary.py`, `src/meedyameta*.py`; GitHub #539.
**Refines:** [D-348](348-chapter-analysis-is-kept-in-the-meedyameta-file-as-an-opaque-payload-that-only-meedyasuite-products-read.md), [D-386](386-the-chapter-analysis-summary-in-the-meedyameta-file-is-built-in-build-85.md).
**Supersedes:** none.
