# D-251 · Chapter pictures may also be kept inside MKV files as custom binary tags, as a setting that is off by default

**Date:** 2026-12-07
**Status:** in force

**Question:** Should MKV files carry chapter pictures inside them, in Matroska tags rather than attached files? (owner question Q4, issue #394)
**Answer:** Owner decision of 7 December 2026: yes, as a Setting, off by default ("Also keep chapter pictures inside MKV files (custom tags)"). Each picture is a binary tag value aimed at one chapter by its UID, never an attached file, so players do not show it as cover art. Measured on 7 December 2026 with MKVToolNix 104.0 and FFmpeg 9.1 on a synthetic file: `mkvpropedit` accepts such a tag and `mkvextract` reads it back byte for byte; an `mkvmerge` remux keeps it; FFprobe ignores it (no extra stream, no cover; twenty 400 KB tags opened in 0.02 s and 16 MB, as without them); an FFmpeg copy DROPS it. So, applied from D-044 and D-046: after any FFmpeg-based rewrite of an MKV with the setting on, the tags are written again with MKVToolNix, and the `.meedyameta` entry stays the portable full copy. From the plan's recommendation, before the setting ships: a check on synthetic files of VLC, IINA, mpv, Plex, Jellyfin, Kodi and Infuse, and the tag name taken from the shared MeedyaSuite tag registry. This replaces ONLY the MKV part of D-126 (3): with the setting off, MKV behaves exactly as D-126 says; MKA, WebM, FLAC and Ogg are unchanged.
**Rules out:** attached files for chapter pictures in MKV (still ruled out by D-126); the setting on by default; shipping before the player check; relying on the in-file copy instead of the `.meedyameta` entry.
**Where:** not built yet ([#419](https://github.com/MeedyaSuite/MacRemuxHelper/issues/419)); measurements on [#394](https://github.com/MeedyaSuite/MacRemuxHelper/issues/394); settings table in `docs/specs/meedyameta.md` 18.3.
**Supersedes:** D-126, in part (part (3), for MKV only: chapter pictures may be stored as custom tags when the new setting is on).

**Issue:** [#394](https://github.com/MeedyaSuite/MacRemuxHelper/issues/394)
