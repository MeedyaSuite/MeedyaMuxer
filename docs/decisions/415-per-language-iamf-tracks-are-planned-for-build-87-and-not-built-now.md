# D-415 · Per-language IAMF tracks are planned for build 87 and not built now

**Date:** 2026-12-14
**Status:** in force

**Question:** The measurement (D-402) showed our own MP4 code can add a second Eclipsa Audio (IAMF) track, one per language, to a finished movie. Should that be built, and when?
**Answer:** Owner's choice, 14 December 2026 (question tool): it is planned for build 87 and not built now. Build 86 keeps today's behaviour of one IAMF track per file. The build 87 work is tracked in one GitHub issue (named below). It must meet the two conditions found in the measurement (the app's own IAMF check must accept a second track; each language's track needs different substream numbers), keep the safe fallback to today's one-track file, check every track bit for bit with the reference decoder, and wait for the owner to try real-device playback, which cannot be tested here.
**Rules out:** building per-language tracks in build 86; shipping a second IAMF track without the bit-exact check on every track or without the fallback to the one-track file; calling it verified before the owner has played it on a real device.
**Where:** not yet built; plan in `docs/plans/iamf-graft-measurement.md`; GitHub #561 and #580 (the build 87 work).
**Refines:** [D-402](402-per-language-iamf-tracks-are-not-built-in-build-86-measured-our-own-mp4-code-can-add-a-second-iamf-track-and-whether-to-build-it-is-the-owners-decision.md).
**Supersedes:** none.
