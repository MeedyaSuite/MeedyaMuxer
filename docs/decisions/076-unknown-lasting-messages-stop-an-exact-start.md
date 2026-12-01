# D-076 · A start by re-compression is refused when the keyframe carries a message the app does not know how to carry

**Date:** 2026-12-01
**Status:** in force

**Question:** the keyframe before a re-compressed run sets things for the pictures after it (HDR details, 3D, orientation). What happens when it carries a kind of message the app has no rule for (for example film grain, colour remapping, 360-degree projection, alpha channel, depth)?
**Answer:** applied from D-073 and the principle "never lose the only good copy; when unsure, change nothing", not asked. D-073 said anything that cannot be copied gives the keyframe start, but only seven lasting kinds were carried and every other kind was dropped without a word, and the section check, using the same lists, called it a match (#171). Now the run is refused, with the kind named, when the keyframe or a picture between it and the run carries a message kind that is not on one of three lists: per-picture kinds that are copied with their picture (filler, user data such as HDR10+ and captions, recorder notes, time codes), the seven lasting kinds that are copied, and kinds that describe only the old compressed data, which are left out. That last list gains 128, 131, 134, 139, 145 and 146. A lasting message on a picture before the run no longer refuses when it is identical to the keyframe's. A copied unit takes the new picture's own first temporal layer number.
**Rules out:** dropping a message kind without saying so; a section check that shares its list with the copy and so cannot see what the copy leaves out.
**Where:** `PICTURE_SEI`, `SKIPPED_SEI`, `unknown_data`, `_first_layer` and `read_source` in `src/lossless.py`; tests `tests/test_picture_metadata.py`.
**Supersedes:** nothing.

**Issue:** [#171](https://github.com/MeedyaSuite/MacRemuxHelper/issues/171)
