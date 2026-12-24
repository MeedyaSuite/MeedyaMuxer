# D-518 · Configuration priority: the per-file or per-job override wins, then the app-wide setting, then the built-in default

**Date:** 2026-12-24
**Status:** in force

**Question:** When the same option can be set in three places (for one file or job, in Settings for the whole app, or by the app's own built-in default), which one wins? (Owner first wrote it the other way round and then corrected it.)
**Answer:** The per-file or per-job override wins; then the app-wide setting (Settings); then the built-in default. A standing rule for every option in every area (owner, 24 December 2026, OWNER-CHANGED from the first wording).
**Rules out:** A setting in Settings overriding a choice made for one file; an option with its own private priority order; a built-in default beating a setting the person has chosen.
**Where:** Not yet implemented; see the issue named below. Applies to every option; D-519 and D-525 are the first uses.
**Supersedes:** none.
**Related:** D-185, D-519, D-525.
Source: UX review of build 97, 24 December 2026.

**Issue:** [#681](https://github.com/MeedyaSuite/MeedyaMuxer/issues/681)
