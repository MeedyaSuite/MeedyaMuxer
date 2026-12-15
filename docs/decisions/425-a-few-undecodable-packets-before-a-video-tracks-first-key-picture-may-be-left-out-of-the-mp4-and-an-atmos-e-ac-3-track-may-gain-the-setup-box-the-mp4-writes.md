# D-425 · A few undecodable packets before a video track's first key picture may be left out of the MP4, and an Atmos E-AC-3 track may gain the setup box the MP4 writes

**Date:** 2026-12-15
**Status:** in force

**Question:** Remux of The Prince of Egypt UHD (an MKV cut from a stream) failed on two further checks after D-419 and D-420: "Track 1 packet payload changed" and "Track 4 changed its spatial codec configuration". Should they stop the job?
**Answer:** Applied from the principles (never refuse a good file over a difference that changes nothing a person sees or hears; never hide the difference). (1) The source's first video packet comes before its first key picture. It cannot be decoded and the MP4 leaves it out. The check now accepts up to 16 such packets, but only when the new file starts on a key picture and every packet from there on has the same bytes (hash compared); the Run Log says how many were left out. (2) Matroska stores no codec setup data for AC-3 and E-AC-3; the MP4 gets a setup box that FFmpeg writes from the audio itself. That is not a change while the profile (which names Dolby Atmos) is the same. A different profile, different setup data on both sides, and other codecs still count.
**Rules out:** accepting a missing real picture; accepting more than 16 leading packets; accepting a lost Atmos profile.
**Where:** `digest_from_first_key`, `video_digest_from_first_key`, `spatial_configuration_changed` in `src/remux_helper.py`; `tests/test_joining.py` (`LeadInPacketTests`, `SpatialConfigurationTests`).
**Refines:** none.
**Supersedes:** none.
