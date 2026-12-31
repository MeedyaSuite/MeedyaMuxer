# D-622 · A switch controls the .nfo file, and it is on by default

**Date:** 2026-12-31
**Status:** in force
**Question:** Put to the owner: "MeedyaMuxer already writes an .nfo file beside each film or episode when it saves library files. Should there be a switch for it?"
**Answer:** The owner's choice, 31 December 2026: "Switch, on by default (Recommended)".
With the switch off no .nfo is written, and one already beside the video is left as it is.
**Rules out:** writing no .nfo by default; an .nfo that cannot be switched off.
**Supersedes:** none.
**Where:** `save_nfo_choice` in `src/engine/library_metadata.py`; Settings, Catalogs; `tests/test_library_names.py`.
**Issue:** #787
