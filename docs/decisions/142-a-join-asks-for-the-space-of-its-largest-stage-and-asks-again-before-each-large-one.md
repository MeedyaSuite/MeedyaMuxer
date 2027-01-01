# D-142 · A join asks for the space of its largest stage, and asks again before each large one

**Date:** 2026-12-04
**Status:** in force

**Question:** how much free space must a join ask for? The old check added every stage's need together and refused a join of about 36 GB as needing about 322 GB (#308).
**Answer:** applied from the owner's request and standing principles (right first time; sensible and user-friendly; when unsure change nothing and say so). The need is the largest stage of any attempt the join can make, never their sum, including FFmpeg's fallback and the attempts with exact starts given up, where they can be reached. Before the join starts the app says the amount, the drive, the step, the free space, the finished size and, when short, what would help. The free space is asked again before each large step; when it has gone the join stops, is not made again another way, removes its unfinished files and publishes nothing. Whether a copy with setup data will be needed is read from each clip's first ten seconds, and assumed where it cannot be read. A working-space drive is not built (#311); the default stays beside the saved file.
**Rules out:** adding the stages together; starting a join the check says cannot fit; dropping or weakening a check to save space; writing the working files anywhere but beside the saved file without a choice.
**Where:** `src/join_space.py`; `join_space_estimate`, `require_room`, `join_check_space` and `run_join_job` in `src/remux_helper.py`; `tests/test_join_space.py`; the guide's "Space and time".
**Supersedes:** nothing.

**Issue:** [#308](https://github.com/MeedyaSuite/MacRemuxHelper/issues/308)

**Superseded in part by:** D-153, D-635
