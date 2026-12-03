# D-084 · A join section starting on a mid-clip keyframe of out-of-order video is not re-compressed by default

**Date:** 2026-12-01
**Status:** in force

**Question:** when a section of a joined video starts on a keyframe in the middle of a clip that stores its pictures out of order (open-group HEVC, common from cameras and encoders), should the app re-compress that section's first second so that VLC, mpv and other FFmpeg-based players show every picture in the right place? (P20, #72 item 1.)
**Answer:** applied from the owner's standing principles, not asked: no, not by default. Nothing changes: the join keeps the source's own packets, and FFmpeg-based players show one picture two places early at that join (Apple's players are right; no picture is lost or changed). Re-compressing a second of video at every such join would cost encoding time and disk space and change the stored bytes, which the "change nothing when unsure" and "never lose the only good copy" principles weigh against a one-picture glitch. It is offered later as a setting that is off by default, so the user can choose it (issue #174).
**Rules out:** re-compressing by default, and inserting an end-of-sequence unit at such a keyframe (measured: FFmpeg then drops the two earlier pictures that are still waiting to be shown).
**Where:** nothing in `src` changes. The measurement is in `docs/plans/run-plan.md`, P20. The setting is issue #174.
**Supersedes:** nothing.

**Issue:** [#174](https://github.com/MeedyaSuite/MacRemuxHelper/issues/174), [#72](https://github.com/MeedyaSuite/MacRemuxHelper/issues/72)
