# D-350 · A queued job is asked its questions when it is added, and a run-now job is asked just before it starts

**Date:** 2026-12-12
**Status:** in force

**Question:** When a job is put in the queue (the list of jobs that run one after another), when are its questions asked? And when a job is started straight away with Run Now, when are its questions asked?
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. A queued job asks all its questions when it is added to the queue, and the answers are kept with that job. A job started with Run Now asks its questions just before it starts. A queued job is not asked its questions later, when the queue reaches it.
**Rules out:** Asking a queued job's questions only when the queue reaches it; asking a run-now job's questions earlier than the moment it starts.
**Where:** Build 84. Plan P7 (`appendToQueue` for queued jobs; the `startRun` loop for Run Now), with the queue in `src/MacRemuxHelperApp.swift`. GitHub #537 (Time Machine) and #503 (queue).
**Refines:** [D-315](315-queued-joins-and-metadata-jobs-run-one-at-a-time-are-set-up-before-the-queue-runs-and-everything-is-asked-when-the-job-is-added.md).
**Supersedes:** none.
