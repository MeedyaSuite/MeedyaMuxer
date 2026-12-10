# D-313 · Joins and metadata-tagging jobs are queueable and trackable in the Queue tab, like remuxes, in build 81

**Date:** 2026-12-10
**Status:** in force

**Question:** Join jobs have to be set up and run one at a time, while remuxes can be batched. Should joins (and file-metadata tagging jobs) be queueable and visible in the Queue tab, and in which build?
**Answer:** Yes. The owner asked that remuxes, joins and file metadata tagging each remain their own workflow (metadata tagging also stays part of remuxes and joins), and that all three can be queued, and are visible and trackable in the Queue tab. The owner asked for it in build 81.
**Rules out:** treating a join as something that can only run immediately and alone; hiding queued joins or tagging jobs from the Queue tab.
**Where:** build 81 (design and details to be recorded when planned; issue to be opened).
**Supersedes:** none.

**Issue:** [#306](https://github.com/MeedyaSuite/MeedyaMuxer/issues/306)
