# D-019 · Each clip's main chapter set joins the main set

**Date:** 2026-11-29
**Status:** in force

**Question:** when chapter sets are combined, which sets go together?
**Answer:** every clip's main set forms the joined main set; the other sets are combined by position after it. Chosen by the assistant, not asked: combining strictly by position (the assistant's earlier choice) made MP4 output drop a clip's main set, against D-014.
**Rules out:** a joined main set, or an MP4 or MOV list, holding a clip's non-main chapters.
**Where:** `src/remux_helper.py`: `joined_edition_document`.
**Supersedes:** D-013, only its rule for combining sets.

**Issue:** [#41](https://github.com/MeedyaSuite/MacRemuxHelper/issues/41)
