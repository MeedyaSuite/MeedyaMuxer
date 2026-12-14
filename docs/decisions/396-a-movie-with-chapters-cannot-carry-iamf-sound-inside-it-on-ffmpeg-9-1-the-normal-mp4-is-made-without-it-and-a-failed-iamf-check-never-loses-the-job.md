# D-396 · A movie with chapters cannot carry IAMF sound inside it on FFmpeg 9.1: the normal MP4 is made without it, and a failed IAMF check never loses the job

**Date:** 2026-12-13
**Status:** in force

**Question:** An IAMF copy of a film with chapters failed with "FL and FR came back 0 samples long". Why, and what should happen?
**Answer:** Measured on 13 December 2026 (60 second excerpt of the owner's film and a generated 5.1 source): FFmpeg 9.1 writes a chapter track into an MP4 that also holds IAMF sound, and such a file cannot be read back (the read-back reports every stream as long as the chapter list and decodes zero samples). It is not Opus quality, loudness copying or the track choice. Applied from the principles (never lose finished work; say plainly what happens; the owner may veto): (1) the separate IAMF copy is written without chapters (the original keeps them) and the Run Log says so; (2) an IAMF sound inside a movie is NOT added when the movie has chapters: the Run Log says why and the normal MP4, with its chapters, is made without the IAMF track; (3) any other failure of the IAMF part of an in-movie job (structure check, read-back) no longer fails the whole job: the normal MP4 is saved without the IAMF sound and the Run Log says why (the job is re-run without it, which costs a second run); other refusals (loss not agreed, no checker, not MP4) are unchanged. Keeping chapters AND IAMF in one MP4 would need our own writer for the chapter track after the IAMF file is made; tracked in GitHub for build 86.
**Rules out:** failing a whole job, after hours of work, because the IAMF part failed; claiming an IAMF-in-movie file with chapters was made.
**Where:** build 85, `src/iamf_create.py` (`-map_chapters -1`, `IamfSoundFailed`), `src/remux_helper.py`, the guide.
**Refines:** [D-356](356-iamf-sound-as-an-extra-track-inside-the-mp4-movie-is-a-per-job-tick-box-off-by-default-mp4-only-never-the-default-sound.md).
**Superseded in part by:** D-397 (point 2).
