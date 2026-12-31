# D-100 · Clips that differ only in their setup data are not a change of picture shape, and are refused with that reason

**Date:** 2026-12-02
**Status:** in force; superseded in part by D-629

**Question:** two HEVC clips of the same size and shape whose setup data (the codec's own settings stored at the start of the track, which can carry HDR10 or encoder messages) differs were judged to differ in "picture shape", so an MKV join said so and an MP4 or MOV join went through the transport-stream route, which writes no HDR10 details. What should Joining do? (#204, D-089, D-097)
**Answer:** applied from the owner's principles "never write a wrong value" and "when unsure change nothing", not asked. A change of picture shape is a change of stored size or of the pixel or display aspect ratio. A difference in setup data alone is not one: such clips go to the ordinary join, which compares setup data and refuses with the plain reason "setup data differs, though the picture size and shape are the same" and joins nothing. Clips whose shape changes keep going the shape route, whatever their setup data does. Making clips with different setup data joinable (keeping each clip's own settings) is not built; it needs the per-section descriptions of D-087 and a measured check, and is tracked in the issue.
**Rules out:** calling a setup-data difference a shape change; sending such clips down a route that drops their HDR10 details without saying.
**Where:** `shape_only_differences` and `align_join_tracks` in `src/remux_helper.py`; `tests/test_issues_203_204.py`.
**Supersedes:** nothing.

**Issue:** [#204](https://github.com/MeedyaSuite/MacRemuxHelper/issues/204)
