# D-563 · Rows with nothing to decide are folded into "Looks right (N)" with a Show button

**Date:** 2026-12-27
**Status:** in force

**Question:** Your Lion King join had 9 sound and subtitle tracks and only one (the Hebrew sound, filled with each short clip's English sound because that is all they have) needed a real look. Should tracks that need no decision be folded away?
**Answer:** Owner's choice, 26-27 December 2026: "Fold them into 'Looks right (N)'". So: rows where a clip supplies a different language or role from the output track, rows the person changed, and rows where the worker recommends nothing are listed first and open ("Please check"); every other row is folded into one line with a Show button. Each folded row keeps its real number. Folding never removes a question or changes an answer (D-522); a row the person changes stays where it is until the window closes.
**Rules out:** Hiding a question; folding a row the person has changed.
**Where:** `JoinReviewLayout.swift` (the please-check rule) and `JoinReviewWindow.swift` (steps A4 and A5 of the plan); `tests/join_review_layout_check.swift`. Not yet reviewed, and no person has opened the window.
**Refines:** [D-522](522-when-clips-differ-a-join-asks-its-questions-in-one-review-window.md), which still stand for everything else.
**Supersedes:** none.
**Refined by:** [D-573](573-a-row-of-the-join-review-is-please-check-when-a-clip-supplies-a-different-language-or-a-different-role-and-the-worker-sends-the-roles.md) (a row of the join review is Please check when a clip supplies a different language or a different role, and the worker sends the roles).

**Issue:** [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
