# D-362 · Adding Dolby Vision to a whole batch reaches the main video only, unless a setting says every video track

**Date:** 2026-12-12
**Status:** in force

**Question:** A film can hold several video tracks (separate picture streams); the owner's Prince of Egypt file has one with Dolby Vision and a second, plain HDR10 one. When "Add Dolby Vision from HDR10" or "from HDR10+" is ticked for a whole batch, which video tracks should it reach?
**Answer:** By default the main video only. The main video is the first video track, the one players show. A new setting in Settings, Remuxing, "Add Dolby Vision to" (choices "The main video only" and "Every video track that can take it"; a batch can copy it into its own options) changes the default. A tick made on one track in a file's own options always wins. Removal options still apply to every track that has the layer. The same rule decides the greyed state, the queue row and the job, so what is shown is what is done (D-113). Dolby Vision is built only from the track's own HDR10 or HDR10+ data: data from one track is never copied onto another, because their grades, sizes and lengths can differ. Owner answer, 12 December 2026 ("Main video only").
**Rules out:** a batch tick silently converting a second video track; copying one track's Dolby Vision or HDR10+ data onto another track; inventing brightness or detail.
**Where:** `src/OptionApplicability.swift`, `src/MacRemuxHelperApp.swift`, Settings page Remuxing; build 84 package P19; GitHub #544.
**Refines:** [D-113](113-every-detail-is-listed-with-its-value-effect-and-severity-and-what-is-shown-is-exactly-what-is-approved.md).
**Supersedes:** none.
