# D-280 · 3D 4K support keeps stereoscopic video on MP4 and MOV, detects and tags it, and converts nothing for now

**Date:** 2026-12-07
**Status:** in force

**Question:** how should MeedyaMuxer handle 3D 4K video, such as the owner's 58.6 GiB MV-HEVC (two views, one per eye) Dolby Vision profile 20 MP4, and frame-packed 3D (both eyes side by side or one above the other in one picture)?
**Answer:** support it in six work packages (#443 to #448, umbrella #442): detect and show it; keep it on MP4/MOV remux (Dolby Vision box for MP4 as well as MOV, both sample descriptions, `vexu` byte for byte, the Apple metadata track and its link); keep refusing MV-HEVC into MKV (MKV cannot hold the second eye) and map frame-packed layouts between MP4 `st3d` and Matroska StereoMode; refuse joins that mix 2D and 3D, layouts or eye order; a per-file Stereoscopic choice (Auto keep, Off marks 2D only for frame-packed video, side-by-side or top-bottom with left or right first; disabled for MV-HEVC); tests. Settled from the owner's principles, recorded as applied and open to being overruled: (A) do not convert MV-HEVC to side-by-side now (it re-encodes, takes hours and loses quality; future option #449); (B) a layout guessed from the file name (HSBS, 3D.SBS) is a suggestion only and never written unless the person chooses it (#450); (C) adding a 3D word to output names is an option, off by default (#451). The source's empty eye flags (`stri` = 0) are kept exactly as they are (D-044). The MV-HEVC eye layer is not the Dolby Vision second layer that D-077 rules out copying, and must not be caught by that rule. Opus reviews after WP2 and WP6; builds are Sonnet at Medium effort.
**Rules out:** converting 3D into another layout without being asked (D-032, D-082 still hold); writing a layout guessed from a file name; adding a 3D word to output names by default; changing the source's eye flags; putting MV-HEVC into MKV.
**Where:** not yet implemented; work packages #443 to #448, umbrella #442.
**Supersedes:** none.

**Issue:** [#442](https://github.com/MeedyaSuite/MacRemuxHelper/issues/442)
