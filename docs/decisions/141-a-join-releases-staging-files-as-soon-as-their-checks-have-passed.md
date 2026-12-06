# D-141 · A join releases its staging files as soon as their checks have passed

**Date:** 2026-12-04
**Status:** in force

**Question:** D-093 lists "releasing staging files earlier (see the tracker)" under "Rules out", pointing to #188. A join of about 36 GB was refused for lack of space (#308). May intermediate files now be deleted before the join ends?
**Answer:** yes, applied from the owner's request to fix the space problem and from the standing principles (never lose the only good copy; every check stays; when unsure keep the file), not asked separately. A re-compressed section releases its plain tail once the tail with setup data is checked, its tail once the joined video is built (its packet table is read first, for the section's check) and the joined video once the section is written; its chapters are written in the same pass. A cut section is released once its copy for MKVToolNix is checked, only where FFmpeg's append cannot be reached (a re-compressed start, or Opus pre-roll), and otherwise once MKVToolNix's result has passed every check. FFmpeg's append releases the MKVToolNix copies before it starts and its own clip copies once the joined file is written; the cut sections stay, because the joined file is checked against them. An MP4 or MOV join releases the intermediate MKV once the export is checked, and the export once the laid-out file is checked. One function does every such deletion, and it removes only a regular file inside the join's own staging folder, never a link and never a source.
**Rules out:** deleting anything outside the join's staging folder; deleting a source (a whole clip used from its start is staged as the source itself); releasing a file that a later check still reads; weakening any hash or picture comparison.
**Where:** `src/join_space.py` (`release_staged`), `src/exact_sections.py`, `build_join`, `stage_for_append`, `append_join_clips` and `run_join_job` in `src/remux_helper.py`; `tests/test_join_space.py`.
**Supersedes:** D-093, in part: its "Rules out" entry about releasing staging files earlier. Everything else in D-093 stands.

**Issue:** [#188](https://github.com/MeedyaSuite/MacRemuxHelper/issues/188), [#308](https://github.com/MeedyaSuite/MacRemuxHelper/issues/308)
