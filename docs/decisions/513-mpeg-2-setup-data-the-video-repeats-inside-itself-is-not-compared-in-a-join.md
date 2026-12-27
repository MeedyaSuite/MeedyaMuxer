# D-513 · MPEG-2 setup data that the video repeats inside itself is not compared in a join

**Date:** 2026-12-22
**Status:** in force

**Question:** two DVD clips differed only in MPEG-2 setup values (custom quantiser matrix, buffer size, display window, picture shape code) that each clip sends again inside the video at every group of pictures, and the join refused them as "codec setup data differs". Even one clip's own headers vary inside it, and a trial join of the clips decoded correctly with every frame identical. Should those values block a join?
**Answer:** no. When a clip's video repeats its sequence header inside the pictures, only what decides whether two clips can share one video track is compared: the coded size, the frame rate, the profile and level, the chroma format and the progressive flag. A clip that does not repeat its header keeps no setup hash, as before. The refusal line for a setup difference is now said on its own, not hidden behind the picture shape line. A related fix: the Dolby and DTS settings of a track placed in an output row are read from that track's own number in its file, not from its row number, which had made the check think a clip's sound stated no dialogue level and refuse the join for the wrong reason.
**Rules out:** refusing a join for matrices, buffer size, bit rate, display window or shape code that the video repeats inside itself; reading a placed track's settings by its row number.
**Where:** `mpeg2_core_setup` and `join_probe` (MPEG-2 branch), `compare_join_clip` (setup wording) and `join_track_settings` in `src/engine/remux_helper.py`; `tests/test_join_own_shape.py`.
**Extends:** [D-001](001-declared-max-bit-rate-does-not-block-a-join.md), which ignored only the declared bit rate and whose safeguard (headers repeat inside the video) is kept.
**Supersedes:** none.
**Refined by:** [D-567](567-a-clip-converted-to-match-the-films-dolby-sound-carries-the-films-dialogue-level-and-a-film-with-none-leaves-it-marked-play-as-it-is.md) (a clip converted to match the film's Dolby sound carries the film's dialogue level).
**Refined by:** D-569
