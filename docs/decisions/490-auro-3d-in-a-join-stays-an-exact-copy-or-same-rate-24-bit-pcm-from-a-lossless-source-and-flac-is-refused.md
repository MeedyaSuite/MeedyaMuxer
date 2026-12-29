# D-490 · Auro-3D in a join stays an exact copy or same-rate 24-bit PCM from a lossless source, and FLAC is refused

**Date:** 2026-12-20
**Status:** in force

**Question:** D-489 says spatial sound, Auro-3D included, "is still refused for every target, PCM included". The code and the earlier Auro decisions (D-012, D-069) say something different: a protected Auro-3D track may be copied untouched, or made into same-rate 24-bit PCM when its source is lossless and the channel count is kept. Which is right?
**Answer:** The earlier Auro decisions stand; D-489's sentence was wrong about Auro-3D. In a join, an Auro-3D track (found, named, chosen, or "not checked" while the protect setting is on) can only be copied untouched, or become 24-bit PCM at the same sample rate and with the same channels from a lossless source (an exact copy of the sound). FLAC, 16-bit PCM, Dolby, DTS and every other target are refused for it, with the plain reason `auro_blocker` already gives. The rest of D-489 is unchanged: Atmos, DTS:X, DTS-UHD and IAMF are refused for every target, PCM and FLAC included.
**Rules out:** reading D-489 as refusing PCM for Auro-3D; offering FLAC for an Auro-3D track.
**Where:** `auro_blocker` in `src/engine/remux_helper.py` (the central gate `join_gate` leaves Auro-3D tracks to it); test `OnlyANonMajorityMatchTests` in `tests/test_join_audio_match.py`.
**Supersedes:** nothing. It corrects the Auro-3D sentence of [D-489](489-pcm-and-flac-stay-allowed-for-labelled-tracks-and-the-labels-they-cannot-keep-are-listed-as-losses.md) in part.
**Refined by:** [D-603](603-24-bit-32-bit-and-float-pcm-is-stored-as-alac-in-mp4-and-mov-and-flac-in-mkv.md)
**Related:** D-012, D-051, D-052, D-069, D-489. This restates earlier owner decisions about Auro-3D; it is not a new owner choice.

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
