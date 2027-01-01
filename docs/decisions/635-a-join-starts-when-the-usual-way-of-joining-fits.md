# D-635 · A join starts when the usual way of joining fits

**Date:** 2027-01-01
**Status:** in force

**Question:** A join tries one method first (MKVToolNix) and, only if its result fails the app's checks, a second one (FFmpeg) that can need more free space. Should it start when there is room for the first method only?
**Answer:** The owner answered yes, start it, and asked for the way the space is worked out to be double checked (a separate audit). The app says both figures. Each later way asks for its own room before it begins; without it the join stops, removes its unfinished files and publishes nothing. Always on, with no setting.
**Rules out:** refusing a join only because a fallback would not fit; starting a fallback without asking for its room; any change to the checks on the result or to your files.
**Implemented in:** `src/engine/join_space.py`, `join_space_estimate`, `join_check_space` and `run_join_job` in `src/engine/remux_helper.py`.
**Supersedes:** D-142, in part: "starting a join the check says cannot fit" is now ruled out only where the usual way does not fit.
**Related:** D-633, D-634.
**Issue:** #803
