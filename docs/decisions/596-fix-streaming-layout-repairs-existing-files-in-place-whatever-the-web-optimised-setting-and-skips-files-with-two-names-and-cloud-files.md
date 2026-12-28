# D-596 · Fix streaming layout repairs existing files in place, whatever the web-optimised setting says, and skips files with two names and cloud files

**Date:** 2026-12-30
**Status:** in force

**Question:** D-594 fixes the layout of files MeedyaMuxer writes from now on, but files already made (and files from other programs) keep an index at the end or subtitle data far from the picture, so Plex still stalls on them. Should there be an action that repairs existing MP4, M4V, M4A and MOV files in place, for one file or a whole folder, without the source files? And what should it do with a file that has two names (a hard link) and with files kept in a cloud service?
**Answer:** Yes (owner, 30 December 2026: "Yes, add it for files and folders"). The action, called Fix streaming layout:
- runs even when the "web-optimised" setting is off, because the person asked for it explicitly;
- counts a file as needing a fix only when its index is at the end or `layout_problem` finds a reason (subtitle, caption or chapter data far from the picture, or unused space). A file with the index first and no 256 KB spare room is fine and is not rewritten; the spare room is still added when a file is rewritten. A file the code cannot judge is reported as "cannot tell" and left alone, never called fine;
- builds the repaired copy in a working folder from `job_control.staging('.meedya-layout-', folder)` beside the file (so clean-up finds a leftover, D-147), checks that the copy is judged fine (the old box-by-box move can leave the problem), carries over dates, permissions and tags, checks the original did not change meanwhile, and replaces the original with one rename inside `job_control.unstoppable()`;
- claims each file as the worker reaches it (`file_claims.claim`, "a streaming layout fix");
- replaces the original and does not put it in the Trash (the copy is checked sample by sample first; a second copy of every film in the Trash would double the space);
- keeps the modification time;
- repairs only mp4, m4v, m4a and mov; never a link, a hidden name, a working file (`.meedya-*`, `.mm-*`), a Finder-locked file, a file in a folder that cannot be written to, or anything inside a package; sidecar files are never touched; one file at a time;
- skips a file with more than one hard link and lists it as "has two names, not changed" (owner choice, 30 December 2026, "Skip it and list it"), because a repair makes a new file, so the other name would keep the old unfixed copy and the film would take up space twice;
- skips cloud files: a file that is only in the cloud (the `SF_DATALESS` flag, or a `.Name.ext.icloud` stub name) or lives in a synced cloud folder (`remote_reason`, D-298) is not read, not downloaded and not changed, and is listed as skipped ("only in the cloud, not on this Mac" / "in a synced cloud folder; skipped for now"). Owner choice, 30 December 2026: "No, release without cloud support for now", because the swap cannot be tested automatically against the real services. The later work is tracked in #750.
**Rules out:** running the action only when the setting is on; calling an unjudged file fine; using `already_web_optimised` as the test for "needs fixing"; a loose `.mm-*.tmp` copy; moving the original to the Trash; repairing one name of a hard-linked file; opening, downloading or swapping a cloud file in this release; passing the file list on the command line.
**Where:** `layout_state` in `src/engine/mp4_edits.py`; `src/engine/layout_repair.py`; `--layout-scan` and `--fix-layout` (`run_layout_scan`, `run_layout_job`) in `src/engine/remux_helper.py`; the `.meedya-layout-` kind in `src/engine/job_control.py`; tests in `tests/test_layout_repair.py`, `tests/test_layout_worker.py` and `tests/test_worker_app_contract.py`. The app side (folder walk, screen, reading the two result lines) is not built yet.
**Refines:** D-116 (what is done to existing files), D-122 (the setting does not decide an explicit action), D-594 (the same layout, applied to existing files), D-298 (the cloud check is reused to skip, not to read), by back-pointer only.
**Supersedes:** none.
**Refined by D-606** (network drives are now repaired; see D-606).

**Issue:** [#749](https://github.com/MeedyaSuite/MeedyaMuxer/issues/749) (cause: [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747); cloud work: [#750](https://github.com/MeedyaSuite/MeedyaMuxer/issues/750))
