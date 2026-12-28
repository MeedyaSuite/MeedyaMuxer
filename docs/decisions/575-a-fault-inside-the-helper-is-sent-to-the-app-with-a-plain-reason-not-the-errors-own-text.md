# D-575 · A fault inside the helper is sent to the app with a plain reason, not the error's own text

**Date:** 2026-12-27
**Status:** in force

**Question:** join_refusal_line sent every error's text as the reason, so an internal fault such as a missing key showed as: Joining failed. 'streams'.
**Answer:** Applied from the plain-English rule. An error that means the helper itself went wrong (a missing key or item, a wrong type, a failed tool, a counting or naming error) is sent with the reason 'The helper hit an unexpected problem. See the Run Log.' and no fixes; the Run Log still holds the full technical trace. Ordinary refusals (a clip that cannot be joined, a full disk) are sent as before.
**Rules out:** showing a raw internal error text to the person.
**Where:** join_refusal_line, INTERNAL_FAULTS in src/engine/remux_helper.py; tests/test_join_job_refusal_line.py.
**Refines:** D-564.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725), [#727](https://github.com/MeedyaSuite/MeedyaMuxer/issues/727), [#722](https://github.com/MeedyaSuite/MeedyaMuxer/issues/722)
