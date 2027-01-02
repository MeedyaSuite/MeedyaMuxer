# D-648 · A ticked 5.1 makes an exact Dolby Digital copy of the 5.1 inside a Dolby Digital Plus 7.1 track

**Date:** 2027-01-02
**Status:** in force

**Question:** A Dolby Digital Plus 7.1 track holds a complete Dolby Digital 5.1 beside its extra speakers. When someone ticks 5.1 under the copies of the versions inside a track, what is made from it?
**Answer:** The owner chose "Exact Dolby Digital copy (Recommended)": the stored 5.1 is copied out unchanged, as a Dolby Digital track.
**Rules out:** ALAC or FLAC made from that lossy 5.1; leaving the stored 5.1 for mix-downs only.
**Implemented in:** src/engine/remux_helper.py (`plan_core_copies`, `stage_core_copy`) and src/apple (the setting, the choices and the list of what each file gets).
**Related:** D-644, D-645, D-647.
**Issue:** #812
