# D-617 · Every sing-along file is saved beside the film

**Date:** 2026-12-30
**Status:** in force
**Question:** The app makes extra sing-along text files (ASS, WebVTT, TTML, notes) but stopped saving them. What should happen?
**Answer:** Owner's words, 30 December 2026: "Save all of them".
Chosen from the research, not the owner's own words: names are `<name>.<language>[.N].singalong.<ending>`; the notes end in `.md` because Kodi and Infuse treat a `.txt` with the video's name as a subtitle; the JSON file is saved too, as D-447 promised; an MKV gets the same files when its sing-along switch is on; a different file of the same name is never replaced.
**Rules out:** making these files and discarding them; a notes file that players list as a subtitle; notes that quote working file names.
**Where:** `plan` in `src/engine/subtitle_files.py`; `subtitle_slot` and `plan_subtitle_names` in `src/engine/library_metadata.py`; `src/engine/singalong_step.py`; `src/engine/singalong.py`; the job code in `src/engine/remux_helper.py`.
**Refines:** D-447, D-554, D-555.
**Issue:** #768
**Refined by:** [D-619](619-a-picture-counts-as-the-apps-own-only-while-proven-and-unchanged-and-the-notes-file-never-blocks.md)
