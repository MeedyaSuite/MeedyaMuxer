# D-364 · An attached file that MP4 cannot hold is a listed detail, rated "Affects playback or quality", that the person agrees to

**Date:** 2026-12-12
**Status:** in force

**Question:** An MKV can hold attached files (an XML note, a text file, a font). MP4 and MOV have no place for them, and the app used to refuse the whole file (so it could not be queued; the owner's Prince of Egypt film has a `kodi-metadata` XML attachment). Now each one is a listed detail the person agrees to before the job runs. How serious should it be rated?
**Answer:** Rated "Affects playback or quality" (the middle of the three levels, the nearest fit), not "Cannot be recovered". The owner chose the milder rating, 12 December 2026. The detail is still listed with its name, type and size and still asked about by default; where the job moves or replaces the original, the dialog says the Trash would hold the only copy. The original file is never changed.
**Rules out:** refusing the file because of an attachment; dropping an attachment without listing it; changing the rating without a new decision.
**Where:** `src/loss_items.py` (`attachment-left-out`), `src/remux_helper.py` (`attachment_not_kept`, `attachment_losses`); build 84 package P18; GitHub #543.
**Refines:** [D-113](113-every-detail-is-listed-with-its-value-effect-and-severity-and-what-is-shown-is-exactly-what-is-approved.md).
**Supersedes:** none.
