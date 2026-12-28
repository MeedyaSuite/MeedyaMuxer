# D-512 · A join trusts the video's own picture shape when the MKV wrapper disagrees, and says so

**Date:** 2026-12-22
**Status:** in force

**Question:** one of three DVD clips (`TB1_t02.mkv`) is marked 4:3 in its MKV wrapper (the outer file), but the MPEG-2 video inside it says 16:9, and players follow the video. An MKV holds one picture shape for the whole file, so what should a join do when a clip's wrapper and its own video disagree about the picture shape?
**Answer:** trust the video's own shape, and say so plainly in the run log, for example "TB1_t02.mkv is marked 4:3 in its file wrapper, but its video says 16:9; treating it as 16:9." The whole join is then written with that shape: the joined MKV declares the video's display shape (`--aspect-ratio` for MKVToolNix, `-aspect` on the FFmpeg route). If the trusted shapes of all clips agree, the join goes ahead. If they still differ between clips, the earlier refusal (D-089, D-049: one shape per MKV) stands. A video that states no shape of its own, or whose first picture cannot be read, leaves the wrapper as the only word. The grouped refusal text is part of the same change: a short plain summary ("These clips can't be joined into one MKV: • Picture shape: … • Sound: … Details are in the Run Log."), the picture's reasons once, then each sound track once, and none of the picture's lines repeated under sound tracks.
**Rules out:** refusing a join because a wrapper contradicts its own video; silently picking either shape without saying; showing the same reason twice or under the wrong heading.
**Where:** `trust_video_own_shapes`, `video_own_pixel_shape`, `JOIN_OWN_SHAPE`, `append_join_clips`, `join_refusal_words`, `check_join_clips` (`why`, `refusal`) and `join_track_menus` in `src/engine/remux_helper.py`; `JoinCheck.Refusal` in `src/apple/MacRemuxHelperApp.swift`; `tests/test_join_own_shape.py`. Applies to MKV (Matroska) clips; MP4 and MOV keep `refuse_container_only_shapes`.
**Refines:** [D-089](089-joining-across-picture-shapes-keeps-whole-clips-in-mp4-and-mov.md), [D-049](049-picture-shape-changes-in-mkv-and-mp4.md)
**Supersedes:** none.
**Refined by:** [D-567](567-a-clip-converted-to-match-the-films-dolby-sound-carries-the-films-dialogue-level-and-a-film-with-none-leaves-it-marked-play-as-it-is.md) (a clip converted to match the film's Dolby sound carries the film's dialogue level).
**Refined by:** D-516, D-568
