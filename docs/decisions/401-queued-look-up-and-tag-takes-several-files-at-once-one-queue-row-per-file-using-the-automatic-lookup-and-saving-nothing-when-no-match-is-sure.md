# D-401 · Queued Look Up & Tag takes several files at once: one queue row per file, the automatic lookup with the catalogs ticked in Settings, a tagged copy in a library-package folder, and nothing saved when no sure match is found

**Date:** 2026-12-14
**Status:** in force

**Question:** Joins and metadata saves can wait in the queue (D-313, D-315), but the look-up-and-tag of a file asks questions as it goes and so only ever runs at once. The owner asked (issue #503) for the queued look-up-and-tag to handle several files in one go. How should it work?
**Answer:** Owner's words: queued look-up-and-tag should handle several files at once. The rest is applied from the principles (never lose the only good copy; when unsure change nothing; preferences become settings with the safe default); the owner may veto.
1. **One button, one row per file.** The Metadata tab gets **Look Up & Tag Several Files…**. The person chooses many files, then one folder. Each file becomes its own queue row, so each can fail, be stopped, be moved, removed or put back on its own. The queue still runs one job at a time (D-315).
2. **The automatic lookup, never the "which catalogs" question.** The file is looked up in the catalogs ticked under Settings, Catalogs, Automatic Lookup. The setting "When a lookup is not sure" applies as for queued remuxes: ask in the app panel, hold for review (listed under Needs review), or skip.
3. **A tagged copy, never the original.** A copy with its sidecar files is saved in a new folder named "<file name> - library package" in the chosen folder. The original is never changed, and replacing the original is not offered for queued look-ups. A folder that already exists is never written over.
4. **Nothing saved when no sure match is found.** A file with no sure match (held, skipped or nothing found), or whose name and own tags name different episodes, saves nothing and its row fails with one plain sentence that says so. A television recording is refused. One file failing does not stop the others.
5. **Local artwork is kept; catalog artwork is fetched at full size** only when the lookup applied, with fan art kept only as JPEG, as the hands-on flow does. No previews and no FLAC removal.
6. **The saved queue.** A queue holding a look-up job is saved as version 2, so build 85 (which would read the job as a remux) sets the file aside instead. A saved job of a kind this build does not know comes back as a failed row ("saved by a newer MeedyaMuxer"), never as a remux.
**Rules out:** one queue row for many files; a "which catalogs" question per file; saving anything when the match is not sure; replacing the original from a queued look-up; reading an unknown saved job kind as a remux.
**Where:** `src/remux_helper.py` (`run_lookup_tag_job`, `lookup_request`, `download_catalog_artwork`, the `--metadata-lookup` dispatch), `src/QueueJobs.swift` (`QueueJobKind.lookupTag`, `LookupQueueRules`), `src/QueueStore.swift` (version 2, `QueueRestore.unknownKindSentence`), `src/MacRemuxHelperApp.swift` (`queueLookups`, `LookUpSeveralButton`, the run loop and Stop branches); checks `tests/test_queued_lookup_tag.py`, `tests/queue_jobs_check.swift`, `tests/queue_store_check.swift`; `docs/USER_GUIDE.md` (Metadata, Queue).
**Refines:** [D-313](313-joins-and-metadata-tagging-jobs-are-queueable-and-trackable-in-the-queue-tab-like-remuxes-in-build-81.md), [D-315](315-queued-joins-and-metadata-jobs-run-one-at-a-time-are-set-up-before-the-queue-runs-and-everything-is-asked-when-the-job-is-added.md).
**Supersedes:** none.

**Issue:** [#503](https://github.com/MeedyaSuite/MeedyaMuxer/issues/503)
