# D-326 · How separate copies of MeedyaMuxer keep out of each other's way

**Date:** 2026-12-10
**Status:** in force

**Question:** What safeguards apply to separate copies (D-324, D-325)?
**Answer:** Applied from the owner's principles after research; listed so they can be vetoed. (1) A file or output name is claimed by one copy at a time, from the moment a job is queued or started, even for two read-only jobs on one source; the claim is held by a lock the system releases if a copy dies. (2) Any other open copy, even an idle one, blocks the after-queue sleep, restart or shut-down. (3) With the setting off, a second copy hands its files to the open copy and quits (silently for the same build; with a short message when the builds differ). Measured: today a copy opened from a different folder already runs beside the first, so "one copy, as now" is newly enforced. (4) Copies already open stay open when the setting is switched off. (5) Only one copy may have Settings open at a time. (6) The menu item is "New Instance"; copies 2 and up show their number.
**Rules out:** two copies working on the same file; one copy shutting the Mac down while another is open.
**Where:** build 82.
**Supersedes:** none.

**Issue:** [#513](https://github.com/MeedyaSuite/MeedyaMuxer/issues/513)
