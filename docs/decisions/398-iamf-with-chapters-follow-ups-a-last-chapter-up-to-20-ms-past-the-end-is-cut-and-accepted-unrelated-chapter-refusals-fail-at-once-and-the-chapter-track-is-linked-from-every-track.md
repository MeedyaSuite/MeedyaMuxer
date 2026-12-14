# D-398 · IAMF with chapters, follow-ups: a last chapter up to 20 ms past the end is cut and accepted, chapter refusals that have nothing to do with IAMF fail at once, and the chapter track is linked from every track

**Date:** 2026-12-14
**Status:** in force

**Question:** The review of D-397 (issue #570) and the build 85 review (issue #566, points 1, 2 and 6) found small gaps in how a movie with chapters and IAMF sound is made. What should each one do?
**Answer:** This refines D-397; it does not replace it.
1. **A last chapter that runs up to 20 ms past the end of the movie is accepted.** Our chapter writer ends the last chapter where the movie ends. If the source's last chapter ran more than 2 ms but no more than 20 ms past that end (measured: a chapter ending at 2.020 s in a 2.011 s movie), the job keeps the IAMF sound and the Run Log says once that the last chapter was cut at the end of the movie. A bigger difference still goes the D-397 way (normal MP4 without IAMF, with the reason).
2. **A chapter refusal that has nothing to do with IAMF fails at once with its own message.** The mixed-pictures refusal, "too many pictures" and a bad edited chapter list are marked as chapter refusals. They no longer cause a whole second run without IAMF that would end with the same message. Any other failure in the chapter step still falls back as in D-397.
3. **Overlapping chapters going into an MP4 or MOV get a Run Log line**, as gaps do: it names each chapter that is cut where the next one starts and by how much (only over 2 ms).
4. **The chapter track of a movie with IAMF is linked from every track**, as FFmpeg links its own chapter track. Measured on 14 December 2026 with a generated 2 second movie: ours was linked from the video track only; with the change it is linked from the picture, both normal sound tracks and the IAMF track. The reference-decoder IAMF check passed, FFprobe listed the same two chapters, this app's reader read the same names and times, and MediaInfo showed the same two chapter menus. Only a job that builds its chapters from the source (the IAMF case) does this; the chapter editor and every other file keep their old links. The second chapter menu entry some readers show is there in both layouts, so linking did not change it; it is left as it is.
5. **A missing MediaInfo no longer fails the job.** The dialogue level is simply not copied and the Run Log says so.
6. **The dialogue level is matched to the sound track by its track ID, not by its place in MediaInfo's list.** An MP4 matches on the ID; a Matroska file (no ID in FFprobe) matches on the track's place in the whole file. A track MediaInfo does not list is not guessed.
7. **Track numbers in IAMF messages count sound tracks the way people count them** (the picture track is not counted): "sound track 1" is the first sound track.
**Rules out:** running the whole job twice to show a refusal that cannot change; copying a dialogue level from a different track because the order differed; calling a chapter cut of more than 20 ms "the same".
**Not done:** playback of the linked layout in QuickTime Player or a real IAMF device was not tried.
**Where:** build 86, `src/remux_helper.py` (`accept_last_chapter_cut`, `chapter_overlaps`, `optional_tool`, the chapter step), `src/chapter_files.py` (`ChapterRefused`), `src/chapter_save.py`, `src/chapter_mp4.py` (`link_every_track`), `src/iamf_create.py` (`parse_dialnorm`, `add_dialogue_level`, `classify_track`), `tests/test_b85_iamf_with_chapters.py`, `tests/test_iamf_create.py`, the guide.
**Supersedes:** nothing.
