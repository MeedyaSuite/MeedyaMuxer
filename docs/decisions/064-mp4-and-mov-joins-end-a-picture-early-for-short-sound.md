# D-064 · MP4 and MOV joins end the last picture early when a section's sound runs out first

**Date:** 2026-12-01
**Status:** in force

**Question:** what does an MP4 or MOV join do when a section's sound ends a few milliseconds before its pictures (usual at 29.97, 23.976 and 59.94 pictures a second), which the D-060 layout refused although `origin/main` saved such joins?
**Answer:** applied from D-038, D-060 and the owner's standing principles, not asked. The section's last picture ends early by the shortfall, so that the next section starts where the sound reaches it. This is allowed only while the shortfall is less than the time that last picture is shown (with 1 ms left over), so no picture is dropped; the sound stays one continuous run and nothing drifts. A longer shortfall keeps the refusal, which names the real cause (the early end, a next section whose sound starts late, or both). A next section whose sound starts late while the earlier sound covers its pictures is refused as before. The Run Log names each clip whose last picture ended early and by how much. The checks of the written file expect exactly the shortened time.
**Rules out:** refusing such a join; dropping a picture; cutting, padding or re-encoding sound; accepting any other shortening of a section.
**Where:** `section_starts`, `shown_for`, `_check_shown` and `_check_sound` in `src/mp4_edits.py`; `section_facts` and `lay_out_join` in `src/remux_helper.py`; design `docs/plans/exact-starts.md` 4.12. Not covered: whole PCM clips whose sound ends early still stop at the export, as on `origin/main` ([#118](https://github.com/MeedyaSuite/MacRemuxHelper/issues/118)).
**Supersedes:** nothing.

**Issue:** [#142](https://github.com/MeedyaSuite/MacRemuxHelper/issues/142)
