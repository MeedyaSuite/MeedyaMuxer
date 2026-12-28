# D-314 · The Run Log starts with the full version and build and lists every task of a batch, each clearly separated

**Date:** 2026-12-10
**Status:** in force

**Question:** What must a Run Log contain at the top, and how are the tasks of a queued batch shown?
**Answer:** (1) Every Run Log, whichever workflow or launch route made it, starts with the full MeedyaMuxer version and build number (found in the app's own Info.plist when the launch route passes only the version). Build 80 missed the build number in logs started from the chapter editor; fixed for build 81. (2) The Run Log includes every task that is run, including each job of a queued batch, and each job is clearly separated from the next by several blank lines and a banner line giving its place ("Job 2 of 5"), name, kind of workflow and start time, followed by a result line (done, failed, stopped), so one job can be told from another. (3) The owner asked that this be in build 81.
**Rules out:** a batch's jobs running together with no visible boundary; a Run Log whose first line lacks the build number.
**Where:** build 81 (`app_version_line` in src/remux_helper.py; the job loop in src/MacRemuxHelperApp.swift).
**Supersedes:** none.
**Refined by:** [D-561](561-the-run-log-holds-a-header-a-plain-summary-and-each-line-once-and-a-failed-job-says-its-reason-in-the-status-line.md)

**Issue:** [#55](https://github.com/MeedyaSuite/MeedyaMuxer/issues/55)
