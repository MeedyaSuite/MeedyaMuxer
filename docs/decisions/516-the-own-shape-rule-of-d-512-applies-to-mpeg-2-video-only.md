# D-516 · The own-shape rule of D-512 applies to MPEG-2 video only

**Date:** 2026-12-22
**Status:** in force

**Question:** D-512 trusts a clip's own video picture shape when its MKV wrapper (the outer file) says something else. An Opus review found it was built for every video type the app reads (MPEG-2, H.264 and HEVC). For H.264 and HEVC a wrapper set to 16:9 over video flagged 4:3 is usually a deliberate fix (for example with mkvmerge), and most players (FFmpeg, mpv, VLC) follow the wrapper's display size, so trusting the video would undo the fix and squash the whole join. What should the rule be?
**Answer:** (card answer "MPEG-2 only, automatic") the rule applies only to MPEG-2 video (your DVD rips), automatically, with the plain note in the Run Log. For H.264 and HEVC a wrapper-versus-video difference is a real difference, as before D-512: the join is refused with the picture-shape reason.
**Rules out:** trusting the video over the wrapper for H.264 or HEVC; asking each time; overriding a wrapper someone set on purpose.
**Where:** `trust_video_own_shapes` in `src/engine/remux_helper.py` (MPEG-2 test); `tests/test_join_own_shape.py` (`WrapperFixedOverH264`). `video_own_pixel_shape` and `refuse_container_only_shapes` (MP4 and MOV route) are unchanged.
**Refines:** [D-512](512-a-join-trusts-the-video-s-own-picture-shape-when-the-mkv-wrapper-disagrees-and-says-so.md)
**Supersedes:** none.
**Refined by:** [D-567](567-a-clip-converted-to-match-the-films-dolby-sound-carries-the-films-dialogue-level-and-a-film-with-none-leaves-it-marked-play-as-it-is.md) (a clip converted to match the film's Dolby sound carries the film's dialogue level).
**Refined by:** D-568
