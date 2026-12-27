# D-562 · The join review window shows numbered cards, the clips side by side when they fit, and the agree tick in the footer

**Date:** 2026-12-27
**Status:** in force

**Question:** The review window listed every sound and subtitle track of the joined file under repeated headings, with a pop-up for each clip, and the agree tick sat far down a long list. How should it look?
**Answer:** Owner's choice, 26-27 December 2026: numbered cards (each with its output track number, source track, language in full, default and forced marks and title); the clips side by side when each gets at least 200 points, stacked otherwise; each needed agree tick moved into the fixed footer with a short count, a Show button and a plain line saying why Join is greyed; the output format in the heading; a bigger opening size. No colour per track. No question is removed and a tick still clears when its list changes (D-522, D-113).
**Rules out:** A colour for each track; removing or hiding any question; a tick that stays after its list changed.
**Where:** `JoinReviewLayout.swift`, `JoinReview.swift`, `JoinReviewBuilder.swift`, `JoinReviewWindow.swift` (steps A4 and A5 of the plan); `tests/join_review_layout_check.swift`. Not yet reviewed, and no person has opened the window.
**Refines:** [D-522](522-when-clips-differ-a-join-asks-its-questions-in-one-review-window.md), which still stand for everything else.
**Supersedes:** none.

**Issue:** [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
