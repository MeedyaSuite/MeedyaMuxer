# D-437 · A Dolby Vision 7 file whose second layer is a separate video track is not changed to 8.1

**Date:** 2026-12-16
**Status:** in force (build 87; tracker #582)

**Question:** D-429 refuses profile 7 held in two separate streams, but a test with real tools showed that a file where the base picture and the second layer are two video tracks was still offered the change, and the second-layer track or the base track alone was converted.
**Answer:** Applied from the owner's principles (when unsure, change nothing and say why; never lose the only good copy). A 7 to 8.1 request is refused, with "Nothing was saved", when the file has two or more video tracks and the track asked for (a) has a different picture size from another video track in the file, or (b) carries the second layer without a base layer, or is a later track holding Dolby Vision data while the first video track has none. The reason shown, greyed, is "This file keeps the Dolby Vision second layer as a separate video track. Changing it to 8.1 is not supported; nothing was saved." Several unrelated video tracks of the same size that each carry their own full profile 7 stay allowed. A base picture with its data in track 1 and a smaller plain second-layer track is refused too (not converted with the second track left behind).
**Rules out:** converting only one half of a base layer plus separate second layer pair; leaving an orphaned second-layer track beside an 8.1 track; trusting the container's own base-layer flag alone (mkvmerge sets it on the second-layer track).
**Where:** `split_layer_tracks`, `refuse_split_layer_81`, `TO81_REASONS['split-layer']` and the check in `eligibility` in `src/hdr_metadata.py`; called from `analyze_movie_hdr` in `src/remux_helper.py` (the app screen reads the same eligible set, so the switch is greyed with the reason); `tests/test_dv81_split_layer.py`.
**Refines:** [D-429](429-changing-dolby-vision-7-to-8-1-is-an-off-by-default-choice-using-dovi-tool-mode-2-with-a-full-second-layer-shown-as-an-approved-loss.md).
**Supersedes:** none.
