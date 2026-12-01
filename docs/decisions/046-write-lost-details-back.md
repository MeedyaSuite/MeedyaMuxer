# D-046 · A detail lost in a copy is written back wherever the format can hold it

**Date:** 2026-12-01
**Status:** in force

**Question:** what should happen when a remux or join drops a name, flag or property of a file or track?
**Answer:** the owner requires the app to add it back after (or during) the job. Every such loss is to be researched and tried; the same applies to missing metadata, flags and properties of the whole file or of one track.
**Rules out:** reporting or accepting a loss without first trying to write the detail into the output. Asking the user to accept a loss (D-032) is for what truly cannot be written.
**Where:** first applied in `src/recording_details.py` (`with_program_tags`), `src/plain_copy.py` (flags) and `src/remux_helper.py` (`mark_described_audio`). The full survey is #70.
**Supersedes:** nothing. Adds to D-032 and D-044.

**Issue:** [#70](https://github.com/MeedyaSuite/MacRemuxHelper/issues/70)
