# D-296 · MKV can hold two views, and the refusal of MV-HEVC into MKV stays for the details it would lose

**Date:** 2026-12-08
**Status:** in force

**Question:** D-280 says MV-HEVC (video with a separate picture for each eye) is refused into MKV because "MKV cannot hold the second eye". The three-file review of 8 December 2026 found a genuine MV-HEVC MKV, so that reason is untrue. Should the refusal go, and what should the app say?
**Answer:** applied from the owner's principles (never lose the only good copy; say what is true), not asked. The refusal stays and the words change. Matroska (MKV) can hold two views. The refusal remains because a copy made by this app would lose the details Apple stores with the two views (which eye is which, the field of view, the depth adjustment) and any Dolby Vision profile 20 record, and Apple devices cannot play MKV (D-044). The message for MKV now says that; the message for WebM still says WebM cannot hold the second view. The app does not write MKV with two views.
**Rules out:** telling a person MKV cannot hold two views; treating the refusal as a container limit; writing two-view video into MKV with the Apple details dropped.
**Where:** `two_view_reason` in `src/remux_helper.py`; `tests/test_refusals_3d.py`; `docs/USER_GUIDE.md` (3D refusals).
**Supersedes:** none.
**Refines:** [D-280](280-3d-4k-support-keeps-stereoscopic-video-on-mp4-and-mov-detects-and-tags-it-and-converts-nothing-for-now.md) (its stated reason only; the refusal stands).

**Issue:** [#479](https://github.com/MeedyaSuite/MacRemuxHelper/issues/479)
