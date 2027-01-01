# D-639 · Remuxes and other large jobs show one honest figure, rounded up to the next 5 GB

**Date:** 2027-01-01
**Status:** in force

**Question:** Should remuxes (a change of container or tracks) and the other jobs that check space, such as HDR changes and files holding several recordings, get the same rounding and corrected figures as joins?
**Answer:** Yes, all of them. An MP4 or MOV remux counts about twice the file, because that is what it uses while it makes the result start playing at once; it still starts as before and is not newly refused, and the larger figure is what macOS is asked to clear. A save that has to make a real copy, on a drive that cannot clone, is checked before anything is written. A figure is only lowered when the lower use has been measured: the HDR, spliced-recording and disc figures are left as they were until then (#808).
**Rules out:** refusing an ordinary remux for lack of room; rounding a check made while a job runs (D-637); lowering a figure without a measurement.
**Implemented in:** `remux_room` and `require_room` in `src/engine/remux_helper.py`; `prepare` in `src/engine/free_space.py`; `room_for_the_copy` in `src/engine/library_metadata.py`.
**Supersedes in part:** D-636
**Related:** D-142, D-633, D-634, D-637.
**Issue:** #808
