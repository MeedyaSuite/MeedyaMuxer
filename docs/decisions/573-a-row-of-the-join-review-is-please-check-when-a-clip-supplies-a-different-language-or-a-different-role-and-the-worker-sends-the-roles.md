# D-573 · A row of the join review is Please check when a clip supplies a different language or a different role, and the worker sends the roles

**Date:** 2026-12-27
**Status:** in force

**Question:** D-563 says a row is Please check when a clip supplies a different language or role (commentary, hearing impaired, forced and so on), but the app compared only the language, so a film with English main sound and English commentary beside a trailer with one English track showed every row as Looks right.
**Answer:** Applied from D-563's own words. The worker sends the output track's roles with each row and each real choice's roles with the choice (a list such as comment; none for the no-track choice). The app compares the roles of the answer now chosen with the row's roles when both are sent and the language agrees, and says it in the worker's words: Clip 2 uses English sound with a different purpose (none marked). Without roles from an older worker only the language is compared, as before. The sentence follows the answers the person picks.
**Rules out:** judging a row by language alone; the app ignoring the role the worker already knew.
**Where:** `pairing_headings`, `pairing_table` in `src/engine/remux_helper.py`; `JoinReviewLayout.check`, `ReviewRow.roles`, `ReviewChoice.roles` in `src/apple/JoinReviewLayout.swift`; `JoinCheck.Pairing` in `src/apple/JoinChecking.swift`; `JoinReviewBuilder.rows`; `tests/join_review_layout_check.swift`, `tests/worker_app_contract_check.swift`, `tests/test_pairing_headings.py`.
**Refines:** D-563.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
