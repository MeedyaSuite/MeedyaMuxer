# D-275 · A silent checking step moves the bar by a capped estimate that stops after four times the expected time

**Date:** 2026-12-07
**Status:** in force

**Question:** Some checks of a remux, a join or a package run one outside program (FFmpeg, FFprobe) that gives no count of its work, so the bar stood still for minutes at 98% and the app warned "No progress seen". What may the bar do during such a step? (#405)
**Answer:** Applied from D-146 and the owner's principles (never a made-up time left; say plainly when nothing advances), for the owner to confirm. Every step that can count its work (bytes read, packets, samples, tracks, seconds of video) reports that count. Only a step that cannot count moves the bar by an estimate from the time it has run and the time it should take at the speed measured on this Mac: it never passes 90% of the rest of that step's share of the bar and it stops moving after four times the expected time, so a step that has truly hung makes the app's "No progress seen" notice appear. Each step is named ("Check 3 of 7: ..."), and the Run Log has a line when it starts and when it ends with its seconds.
**Rules out:** a bar that parks near the end for the whole of a long check; an estimate that claims a step is finished before it is, or that goes on for ever and hides a hung program; a percentage that goes back.
**Where:** `src/check_steps.py`; its use in `src/remux_helper.py` (the remux checks, the package and publish steps, the join), `src/library_metadata.py` (`package`), `src/job_progress.py` (a join's steps), `src/trickplay.py`; `tests/test_progress_405.py`.
**Supersedes:** nothing. The long-job progress rules recorded earlier all stay in force.

**Issue:** [#405](https://github.com/MeedyaSuite/MacRemuxHelper/issues/405)
