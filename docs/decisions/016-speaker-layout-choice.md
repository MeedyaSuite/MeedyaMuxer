# D-016 · Keep speakers by default, with upmix or downmix offered

**Date:** 2026-11-29
**Status:** in force

**Question:** what happens when clips give one audio track different speaker layouts?
**Answer:** offer two choices. Default "Keep speakers": a clip with fewer speakers plays from the matching ones and the rest are silent. The other choice upmixes or downmixes as needed.
**Rules out:** upmixing or downmixing unless the user chooses it.
**Where:** `src/remux_helper.py` Joining; being implemented.
**Supersedes:** nothing. It changes the earlier code behaviour of refusing all channel differences.

**Issue:** [#44](https://github.com/MeedyaSuite/MacRemuxHelper/issues/44)
