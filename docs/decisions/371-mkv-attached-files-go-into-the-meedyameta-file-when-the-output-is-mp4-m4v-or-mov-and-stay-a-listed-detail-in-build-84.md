# D-371 · MKV attached files go into the .meedyameta file when the output is MP4, M4V or MOV, and stay a listed detail (build 84)

**Date:** 2026-12-12
**Status:** in force

**Question:** MP4, M4V and MOV have no standard place for an MKV's attached files (for example the Kodi `kodi-metadata` XML note). Can they be kept in the `.meedyameta` file instead, and in which build?
**Answer:** Yes, in build 84 (owner, 12 December 2026, choosing it over build 85 and over not doing it). The remux writes each attached file the output cannot hold as an entry in the `.meedyameta` file's `attachments` (spec section 10: role `nfo` for an XML or NFO note, `font` for a font, else `other`; size limits of D-250; each one's SHA-256). It stays a listed detail the person agrees to, rated "Affects playback or quality" (D-364), and its text says where it is kept, as D-256 says ("Kept in <name>.meedyameta beside the file, not inside it."). The write follows the existing sidecar setting (D-249); when no `.meedyameta` file is written, or the item is over its size limit, the detail reads as today (not kept; only the original keeps it). Applied from the owner's principles, not asked: nothing is embedded inside the MP4 itself in this build (a custom box is a later idea; whether other tools would keep it is unverified).
**Rules out:** hiding the detail because it is kept beside the file; changing the original MKV; embedding in the MP4 in this build.
**Where:** not yet built; `src/meedyameta_sidecar.py`, `src/loss_items.py`, `src/remux_helper.py`; GitHub #552.
**Refines:** [D-364](364-an-attached-file-that-mp4-cannot-hold-is-a-listed-detail-rated-affects-playback-or-quality-that-the-person-agrees-to.md); follows [D-256](256-an-item-kept-only-in-the-meedyameta-file-is-still-listed-and-approved-as-a-loss-and-its-text-says-where-it-is-kept.md), [D-250](250-large-items-such-as-booklets-and-animated-cover-art-are-kept-inside-the-one-meedyameta-file-within-size-limits-that-are-settings-with-a-fixed-ceiling.md).
**Supersedes:** none.
