# D-414 · The analysis-block readers refuse a block with bytes after the end of its compressed data, with the reason "bad-compression"

**Date:** 2026-12-14
**Status:** in force (the owner decided it on 2026-12-14 through the question tool)
**Refines:** [D-408](408-the-analysis-block-core-crate-refuses-repeated-keys-lone-carriage-returns-and-very-deep-nesting-and-checks-its-length-sum-bytes-after-the-compressed-data-stay-an-open-question.md) (it answers the fifth item, left open there)

**Question:** A chapter-analysis block (the small sealed summary kept in a `.meedyameta` file) holds compressed data. If someone hand-makes a block with extra bytes after the end of that compressed data, should the readers accept it (as they did) or refuse it?
**Answer:** Refuse it. Both readers, the Rust crate `meedya-analysis-block` and the Python reference, answer "bad-compression" for a block with anything after the end of its compressed data. There is a new shared test vector, "bytes-after-compressed-data", and the spec (`docs/specs/analysis-block.md` in MeedyaSuite-core, section 5, row 9) now reads "not a complete deflate stream, or bytes after its end".
**Rules out:** the alternative of leaving the readers as they were and writing in the spec that such bytes are ignored; two different blocks meaning the same thing. No correct writer ever made such a block, so no real block stops reading.
**Where:** MeedyaSuite-core (private, under MWBMPartners), commit 3096d07 on `feature/work-in-progress` (also branch `b86-p14a`). The app needs no code change; the shipped helper picks it up at the next helper rebuild. Tracker: MeedyaSuite/MeedyaMuxer#577.
**Supersedes:** none.
