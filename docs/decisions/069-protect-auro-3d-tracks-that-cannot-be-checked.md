# D-069 · A track that cannot be checked for Auro-3D is protected unless a setting says otherwise

**Date:** 2026-12-01
**Status:** in force

**Question:** automatic Auro-3D detection sometimes cannot check a track (it will not decode, the check runs out of time, or the parts read are silent). What should happen to such a "not checked" track when a new file is made?
**Answer:** the owner: "Protect, with a setting". Such a track can only be copied or turned into 24-bit uncompressed sound. A setting, on by default, protects tracks that cannot be checked; turning it off lets them be converted as usual, still shown as "not checked".
**Rules out:** converting an unchecked track to a lossy or lower-precision format while the setting is on; showing an unchecked track as not Auro-3D.
**Where:** not built yet.
**Supersedes:** nothing.
**Refined by:** [D-603](603-24-bit-32-bit-and-float-pcm-is-stored-as-alac-in-mp4-and-mov-and-flac-in-mkv.md)

**Issue:** [#38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38)
