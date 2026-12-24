# D-540 · Typed start and end times are checked at once, and switching between Time and Frame converts what was typed

**Date:** 2026-12-24
**Status:** in force

**Question:** A mistyped time, or an end before the start, is reported only after Join; switching between Time and Frame (counting pictures instead of time) clears everything typed. What should happen?
**Answer:** Times are checked at once, with a short note beside the box when the person leaves it; switching between Time and Frame converts what was typed instead of clearing it (issue #452) (owner, 24 December 2026).
**Rules out:** Reporting a bad time only after Join; clearing typed trims on a switch.
**Where:** Not yet implemented; see the issue named below.
**Refines:** [D-284](284-switching-trim-by-time-or-frame-while-trim-sections-are-typed-asks-first-and-clears-them.md), which still stand for everything else.
**Supersedes:** none.
**Related:** D-011.

**Issue:** [#452](https://github.com/MeedyaSuite/MeedyaMuxer/issues/452)
