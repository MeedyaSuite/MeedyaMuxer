# D-472 · The old "minimum cache" track setting is dropped without asking and named in the Run Log

**Date:** 2026-12-18
**Status:** in force

**Question:** Discs ripped with MakeMKV carry a small setting on each video track called "minimum cache" (a hint about how much the player should buffer ahead; the Matroska format has since deprecated it). Our tools cannot write it into a remuxed copy, so the app treated it as a loss and stopped the job until the person approved it ([D-113](113-every-detail-is-listed-with-its-value-effect-and-severity-and-what-is-shown-is-exactly-what-is-approved.md)), which also stopped queued batch jobs. Should dropping it just be allowed without asking? (#621)
**Answer:** Yes. The owner chose "Allow it, list it in the Run Log". The setting is cosmetic and needs no approval, whatever its value (MakeMKV writes 1; a large value is ignored by players in the same way, because the element is deprecated), so one rule covers every value. It is no longer in the list shown before a job, and the after-copy check does not stop on it. The Run Log says, for each track, "The minimum-cache setting (an old playback hint) of track N was not kept." Every other track setting a copy cannot write (for example the maximum cache, header compression or the track time scale) is treated exactly as before.
**Rules out:** stopping a job or a batch for the minimum cache alone; treating the maximum cache or any other unwritable setting as cosmetic on the strength of this decision.
**Where:** `COSMETIC_TRACK` and `quiet_drops` in `src/engine/matroska_keep.py`; `verify_matroska_details` in `src/engine/remux_helper.py`; `tests/test_matroska_keep.py`.
**Supersedes:** none (it narrows one part of D-113: this one detail is no longer listed and approved).
