# D-301 · Animated picture captions get an overlay test first, and captions are moved inside a cropped picture in the output itself

**Date:** 2026-12-09
**Status:** in force

**Question:** (1) How should the "lighting up" animation of karaoke and sing-along picture captions (PGS) be kept for MP4 and MOV, which cannot hold PGS? (2) What should happen to a caption that sits in a black bar that the person crops away? The owner answered (1) "Test an overlay track first" and (2) "Rather than adding a second set of caption files (PGSs) could we not just have them reposition for the cropped video version, even if they're now inside the video?"
**Answer:** (1) Run a 10-second test of a see-through overlay video track (HEVC with alpha) that the owner tries in QuickTime Player, iPhone or Apple TV, Infuse, VLC and Plex; build it only if two or more show it and let it be switched off. If it fails, offer an optional captioned copy (captions drawn into the picture) as a separate file, off by default. The MV-HEVC two-view idea is rejected (3D players would show broken 3D, 2D players would never show the captions, no player lets the person choose a view). (2) When the person crops the picture, the captions in the OUTPUT are repositioned by the crop (position minus the removed margin, scaled if the picture is resized); a caption that would fall in a removed bar is moved just inside the edge of the picture, over the film. This is done in the output's own caption track, not as an extra second caption file; the source file is never changed, so the original captions are always still there. A caption taller than the picture that remains is refused and the person is told. The check that the moved caption is right compares rendered pixels at the expected offset. Applied from the principles (never lose the only good copy): the original source and its original captions stay untouched.
**Rules out:** adding a second moved caption file beside the output; burning captions in automatically; MV-HEVC or MVC as a caption carrier; shipping any disc picture.
**Where:** issue #488 (build order), `src/caption_tracks.py` (`reframe_pgs`), `src/remux_helper.py` (`subtitle_rectangle`, `write_cropped_pgs`, `ask_pgs_crop`), `src/pgs_images.c`.
**Supersedes:** none.
**Refines:** D-133 (cropping scope is unchanged; this only decides the caption position rule).

**Issue:** [#488](https://github.com/MeedyaSuite/MacRemuxHelper/issues/488)
