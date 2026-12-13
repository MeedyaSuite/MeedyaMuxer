# D-381 · An MKV gets the large poster as its attached cover, and a cover it already holds is swapped for it

**Date:** 2026-12-13
**Status:** in force

**Question:** When the app saves an MKV with a large poster from a catalog lookup, and that MKV already has a cover picture inside it, should the new poster replace the old cover, should the old cover be kept, or should the file be left alone? (An MKV can carry pictures as attached files; a "cover" is the one named cover.jpg or similar that players show as the front picture.)
**Answer:** Owner's answer of 13 December 2026: swap it. The large poster becomes the cover picture inside the saved MKV (an attached file named cover.jpg, or cover.png for a PNG, by the Matroska cover naming rules), as an MP4 or MOV gets it (D-376). If the MKV already holds a cover (cover.* or small_cover.*), the new large poster replaces it in the saved copy; the original file is untouched elsewhere. The Run Log says in plain words that the old cover was replaced, or that the poster was added when there was none. A landscape cover (cover_land.*) and other attached files are kept. With no poster in the job, the file's own cover is not touched. The picture follows the same size ceilings and format limits as the MP4 cover (D-129, D-377), and the poster already fetched for the sidecar is reused, so no new request is made.
**Rules out:** keeping the old cover beside the new one; skipping the embed when a cover exists; deleting any attached file other than the old cover pictures.
**Where:** `src/library_metadata.py` (`write_matroska` with `cover`, `_package`, `_matroska_edit_losses`), `src/matroska_keep.py` (`differences` and `_attachment_losses`, `replaced_attachments`), `src/remux_helper.py` (the Run Log line); test `tests/test_mkv_cover_embed.py`; issue #556.
**Refines:** [D-376](376-artwork-is-always-the-biggest-available-never-a-small-copy-it-is-embedded-too-and-a-new-lookup-replaces-earlier-sidecar-artwork.md).
**Supersedes:** none.
