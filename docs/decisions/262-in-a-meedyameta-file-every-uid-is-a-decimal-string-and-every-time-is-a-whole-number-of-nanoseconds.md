# D-262 · In a .meedyameta file every UID is a decimal string and every time is a whole number of nanoseconds

**Date:** 2026-12-07
**Status:** in force

**Question:** How are 64-bit IDs and exact chapter times written in JSON? (plan item S10)
**Answer:** Applied from D-235 and the JSON number limits, not asked. JSON numbers above 2^53 lose precision in JavaScript and in some Swift and Rust readers, so every UID (edition, chapter, track, segment edition) is a decimal string, value 1 to 2^64 - 1, and SegmentUIDs are 32 hex digits. Every time is a whole number of nanoseconds from 0 to 2^53 - 1 (about 104 days), never rounded in the sidecar. No number in the format has a fraction or exponent, in any 1.x version.
**Rules out:** UIDs as JSON numbers; times as decimals or "00:01:02.5" strings; rounding times in the sidecar.
**Where:** `docs/specs/meedyameta.md` sections 3 and 8.3; vectors v10, h11, h25.
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
