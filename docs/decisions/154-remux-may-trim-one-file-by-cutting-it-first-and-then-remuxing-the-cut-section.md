# D-154 · Remux may trim one file: the section is cut first by the one-clip join and the cut section is then remuxed with every option the person chose

**Date:** 2026-12-06
**Status:** in force

**Question:** may Remux cut one section out of a file (a Start and an End), and how? The owner asked on 6 December 2026: "Can we include optional Trim functionality to the Remux workflow as well?, provided it allows us to keep source audio formats especially things like spatial/matrixed audio etc", and on the same day decided that all of the plan is to be in the next build. (#322)
**Answer:** Yes. A remux job may carry one optional `trim` (Start, End, Time or Frame, start method). With a blank Start and End there is no trim and the job takes today's path unchanged (D-011). With a trim, the worker first cuts the section into a staged file of the output's own container by the one-clip join (the same cut, start methods, chapter moving, subtitle cutting and packet-hash proof as Joining: D-034, D-040, D-074, D-085, D-090, D-093), then runs the ordinary remux on that staged file with every option of the job. Both stages are checked before anything is published, a failure or a Stop at either stage leaves no file, and the original is never touched. The percentage is one number that never goes back (D-146). Applied from the owner's request and the named decisions, not asked.
**Rules out:** a second, separate cutter for Remux; changing what a job without a trim does; publishing anything before both stages have passed their checks.
**Where:** `run_native_job`, `cut_for_trim`, `trim_request`, `ScaledProgress`, `run_join_job(staged=True)`, `src/remux_trim.py`; `tests/test_remux_trim.py`; plan `docs/plans/remux-trim.md`.
**Supersedes:** nothing.

**Issue:** [#322](https://github.com/MeedyaSuite/MacRemuxHelper/issues/322)
