# D-637 · Only figures shown before a job starts are rounded up; rechecks during a job are exact

**Date:** 2027-01-01
**Status:** in force

**Question:** Does the 5 GB rounding of D-636 also apply to the room checks made while a join is running?
**Answer:** No. Applied, not asked. D-636 included the rechecks before large steps; that was our reading, not the owner's words. Rounding a recheck could refuse a join hours in although it had exactly the room it was asked for, which the owner's rounding (a buffer before starting) was never meant to do. Only figures shown or required before a job starts are rounded.
**Rules out:** rounding any check made after a job has started.
**Implemented in:** `require_room` in `src/engine/remux_helper.py`.
**Supersedes in part:** D-636
**Related:** D-142, D-635, D-636.
**Issue:** #808
