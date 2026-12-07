# D-233 · CEA-608 and CEA-708 are judged separately and matched by language, and the job skips a caption track that already exists

**Date:** 2026-12-07
**Status:** in force

**Question:** When does a file already "have CEA" for a subtitle, so that adding a caption track would only make a copy (A)? And should the job itself skip making a caption track for a subtitle that already has one (B)? (owner, 7 December 2026, answering the two questions of the #388 plan.)
**Answer:** (A) CEA-608 and CEA-708 are judged separately and matched by language. A subtitle (text or bitmap) already has its CEA-608 when the file already has a separate CEA-608 caption track in the same language; likewise for 708. An English CEA-608 track does not stop CEA-708 being added from the English subtitle. A caption track or subtitle with no language never blocks the option: when unsure, the option stays available. Captions carried inside the video picture data do not count as an existing caption track for MP4 and MOV (the option stays available with a note). (B) The job also skips making a caption track for a subtitle that already has one in that format and language, and says so in the Run Log, for example "English CEA-608 already present, not added." The screen rule and the job rule come from ONE function, `cea_plan`, so they cannot disagree.
**Rules out:** judging 608 and 708 together (any caption track covering every subtitle in its language); matching by language and subtitle kind (SDH or not); a job that makes a duplicate caption track while the screen says the option is greyed.
**Where:** `cea_plan`, `cea_covered` and `cea_language_key` in `src/caption_tracks.py`; the inspection field `ceaPlans` and the `motion-video` capability in `queue_inspection` (`src/remux_helper.py`); the run-time skip in `remux` and `attach_caption_files` (`formats_by_input`); `tests/test_cea_plan.py`. The matching `aacPlan` field is built by `queue_aac_plan` (tests in `tests/test_aac_plan.py`).
**Supersedes:** nothing.

**Issue:** [#388](https://github.com/MeedyaSuite/MacRemuxHelper/issues/388)
