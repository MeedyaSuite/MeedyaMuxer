# D-006 · Keep Dolby settings on converted clips and look for a way to add range compression

**Date:** 2026-11-29
**Status:** in force

**Question:** what should a clip converted to Dolby carry, given FFmpeg cannot create compr and dynrng?
**Answer:** the fixed settings, and also look for other tools that can encode, or calculate and add, the missing ones as an additional option.
**Rules out:** dropping the fixed settings; treating the research as done without evidence.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing.

**Issue:** [#39](https://github.com/MeedyaSuite/MacRemuxHelper/issues/39)
