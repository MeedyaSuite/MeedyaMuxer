# D-500 · The Plus FFmpeg also includes libass, libbluray and SRT, and the same rule binds MeedyaConverter

**Date:** 2026-12-22
**Status:** in force

**Question:** The first full Plus FFmpeg left out libass (subtitle drawing), libbluray (reading Blu-ray discs) and SRT (network streaming) because nothing uses them yet. Should they be in?
**Answer:** Yes. The Plus FFmpeg includes them even though nothing uses them yet, because later work may (MeedyaConverter certainly will). The rule in D-499 therefore reads "everything buildable, nothing left out because it is unused today". The same rule is a stipulation for MeedyaConverter: its own internal test build for internal testing and QA must carry a full FFmpeg with every component, licence-restricted ones included, never published, and its tests run against it. The note is recorded on a MeedyaConverter GitHub issue.
**Rules out:** leaving a component out of the Plus FFmpeg because it is not used yet; publishing any Plus or internal-QA build.
**Where:** `tools/build-plus-ffmpeg.zsh`, `BuildApp.command` (the Plus copy); a MeedyaConverter issue for that project.
**Refines:** [D-499](499-the-plus-ffmpeg-has-every-component-including-licence-restricted-ones-and-all-tests-run-against-it.md)
**Supersedes:** none.
**Refined by:** [D-501](501-every-internal-qa-build-of-every-meedyasuite-product-carries-every-ffmpeg-component-now-and-in-future.md) (all components, all products, now and in future).
