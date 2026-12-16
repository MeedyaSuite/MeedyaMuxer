# D-387 · Build 85 queue, IAMF and loudness details (applied from the principles)

**Date:** 2026-12-13
**Status:** in force

**Question:** Several smaller points of build 85 that the owner's standing principles already settle.
**Answer:** Applied from the principles (never lose the only good copy; when unsure change nothing; preferences become settings with the safe default); not asked; the owner may veto. (1) Waiting jobs come back after a quit or crash as waiting and never start by themselves; each is checked again when it runs (D-315). A job that was running at a crash comes back as failed with Put Back in Queue (D-378). (2) A job put back while a queue runs runs in that same run, as an added job does (D-355); this adds to D-378. (3) With several languages or track types, IAMF gets one separate track for each language and type, after the normal tracks and never the default (D-356); within a group the track with the most speakers is used, preferring lossless. (4) Loudness: the measured value fills IAMF's required fields; the source's own dialogue level (Dolby dialnorm) is copied into the optional dialogue-anchored field only when it is a real value (not the "unset" -31); both are logged. (5) The MKV cover swap stays limited to catalog-lookup posters (D-381).
**Rules out:** a queue that starts by itself after a restart; a duplicate of every IAMF mix inside one track; guessing a loudness value when none was measured.
**Where:** build 85, packages P4 and P7; GitHub #503, #561.
**Refines:** [D-315](315-queued-joins-and-metadata-jobs-run-one-at-a-time-are-set-up-before-the-queue-runs-and-everything-is-asked-when-the-job-is-added.md), [D-378](378-a-failed-job-can-be-put-back-in-the-queue-with-the-answers-it-was-added-with.md), [D-356](356-iamf-sound-as-an-extra-track-inside-the-mp4-movie-is-a-per-job-tick-box-off-by-default-mp4-only-never-the-default-sound.md).
**Supersedes:** none.
**Superseded in part by:** [D-392](392-one-iamf-track-per-file-from-the-main-or-original-language-lossless-first-then-lossy.md) (point 3: one IAMF track per language and type is not possible with FFmpeg 9.1).
