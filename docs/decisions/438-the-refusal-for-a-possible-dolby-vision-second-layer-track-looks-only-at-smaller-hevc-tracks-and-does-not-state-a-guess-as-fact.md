# D-438 · The refusal for a possible Dolby Vision second-layer track looks only at smaller HEVC tracks and does not state a guess as fact

**Date:** 2026-12-16
**Status:** in force (build 87; tracker #582)

**Question:** After D-437 an unrelated H.264 alternate angle or motion-JPEG preview track blocked an ordinary profile 7 file, and the greyed reason said the file "keeps the second layer as a separate track" when that was only a guess.
**Answer:** Applied from the owner's principles (when unsure change nothing and say why; do not state a guess as fact). Rule (a) of D-437 now counts another video track as a possible second-layer partner only if it is HEVC and its picture is not larger than the Dolby Vision track's; other codecs and larger pictures are unrelated. Rules (b) and the same-size allowance are unchanged. The greyed reason now reads "This file has another video track that may be the Dolby Vision second layer. Changing it to 8.1 is not supported, so it is left as it is." "Nothing was saved" is kept only in the messages of jobs that actually fail.
**Rules out:** refusing a profile 7 file because of an unrelated H.264 or motion-JPEG video track or a larger HEVC track; stating as fact that a track is the second layer.
**Where:** `split_layer_tracks`, `_area` and `TO81_REASONS['split-layer']` in `src/hdr_metadata.py`; `tests/test_dv81_split_layer.py`; the clause in the Dolby Vision section of `docs/USER_GUIDE.md`.
**Refines:** [D-437](437-a-dolby-vision-7-file-whose-second-layer-is-a-separate-video-track-is-not-changed-to-8-1.md).
**Supersedes:** none.
