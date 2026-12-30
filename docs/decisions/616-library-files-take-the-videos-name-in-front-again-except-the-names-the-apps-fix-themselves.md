# D-616 · Library files take the video's name in front again, except the names the apps fix themselves

**Date:** 2026-12-30
**Status:** in force
**Question:** Should the pictures and other library files saved beside a video carry the video's name in front?
**Answer:** Owner's words, 30 December 2026: "a few days a go when i corrected you abaout naming for media sidecar files, i think i got it wrong! Can you do some research to confifrm what it should be, and then correct what you generate." The research confirmed it. On posters and episode pictures: "Lets cover what Kodi, Jellyfin, Emby, Plex and Infuse document." On background and logo: `-fanart` and `-clearlogo`, one copy of each.
So: films save `<name>-poster` and `<name>.jpg`; episodes save `<name>-thumb` and `<name>.jpg`; `<name>-fanart` and `<name>-clearlogo` are the only background and logo names.
Chosen from the research and the owner's principles, not the owner's own words: (1) the second copy for Plex and Infuse has a switch, on by default; (2) a season poster is saved once per season under the names the five apps document, in the series folder too, but only when that folder is clearly the show's, and nothing there is ever replaced; (3) no landscape picture is made by copying the fanart; (4) `<name>.manifest.json` replaces `manifest.json`, and `movie.nfo` is no longer made; (5) `<name>.plexmatch` is never made, because Plex does not read it; (6) `folder.jpg` only in a folder of one title or one season; (7) a file not listed in this title's earlier manifest is treated as the person's; (8) old plain files go to the Trash only when provably ours, replaced, and alone in the folder.
**Known gap:** Emby documents backgrounds only under plain names. Not tested.
**Other apps:** Nova, Zidoo, Serviio, Universal Media Server and JRiver are covered by the same names. No extra file is made for any other app.
**Rules out:** plain `poster.jpg`, `fanart.jpg`, `backdrop.jpg`, `landscape.jpg` and `manifest.json`; `<name>-backdrop`, `<name>-logo` and `<name>.plexmatch`; replacing anything in a series folder; touching pictures made by other software without a lookup.
**Where:** `final_picture_name`, `pictures_to_write`, `season_poster_targets`, `package`, `publish_flat_package`, `retired_names`, `local_artwork` in `src/engine/library_metadata.py`; `tests/test_library_names.py`; "Where files go" in the guide.
**Supersedes:** D-553; D-559 in part (its plain names, and its dropping of `<name>.jpg`; plain `folder.jpg` stays); D-375 in part (the season poster's place, when the series folder is known).
**Refines:** D-555 (its open point 6 is solved, because each title has its own manifest), D-259 (the manifest's name), D-376, D-395.
**Issue:** #568
**Refined by:** [D-619](619-a-picture-counts-as-the-apps-own-only-while-proven-and-unchanged-and-the-notes-file-never-blocks.md)
**Superseded in part by:** [D-621](621-without-a-lookup-pictures-already-there-are-never-touched-only-missing-ones-are-added.md)
