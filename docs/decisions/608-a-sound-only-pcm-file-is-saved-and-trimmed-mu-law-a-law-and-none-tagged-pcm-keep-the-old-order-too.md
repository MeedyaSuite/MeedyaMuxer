# D-608 · A sound-only PCM file is saved, and trimmed mu-law, A-law and NONE-tagged PCM keep the old order too

**Date:** 2026-12-28
**Status:** in force

**Question:** The fourth independent review found two faults in how a MOV or MP4 with uncompressed (PCM) sound is saved. (1) A file whose only stream is PCM sound (no picture) was refused on chapter save and title edit with "The packets of the file could not be read to check the copy", although build 111 saved it: the packet check leaves PCM out (its sound is compared as one hash), and with nothing left to list FFmpeg stopped with an error. (2) The rule that a trimmed PCM sound is not re-ordered (D-605) only covered the formats with a fixed frame size, so a start-trimmed MOV with mu-law, A-law or NONE-tagged sound was still re-ordered and then refused on title edit and metadata save. Also, D-605 said a speed change counts as trimmed but the speed was never looked at.
**Answer:** (1) The packet check skips the packet listing when no picture, non-PCM sound or subtitle stream is left; the whole-sound hash of each PCM stream still runs, so a damaged byte is still caught. (2) Mu-law, A-law and NONE-tagged PCM are judged for trimming exactly like the other PCM formats: a trimmed one is not re-ordered, gets the index moved to the front and says "left in its old order: its uncompressed sound has been trimmed" in the Run Log. (3) A sound edit that plays at any speed other than normal now counts as trimmed, as D-605 always said. Decided from the owner's earlier answers (28 December 2026: "Old order for trimmed PCM"), applied to the formats the first rule missed. Not decided here: saving the metadata of a file with no picture at all is refused for every codec ("No playable video dimensions available"); that is a separate, older limit and is not caused by the sound format.
**Rules out:** refusing a sound-only PCM file; re-ordering a trimmed mu-law, A-law or NONE-tagged track; ignoring the speed of an edit.
**Where:** `packet_digest` in `src/engine/chapter_save.py`; `_plays_whole_sound` and `_layout_tracks` in `src/engine/mp4_edits.py`; tests in `tests/test_mp4_layout_sound_only_and_law.py`.
**Refines:** D-601, D-605.
**Supersedes:** none.
**Refined by:** D-610.

**Issue:** [#747](https://github.com/MeedyaSuite/MeedyaMuxer/issues/747)
