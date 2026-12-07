# D-245 · A video is searched in MusicBrainz only when it has music tags or is marked "Concert or music video"; a matched concert is labelled "Music Video" in MP4 and MOV tags

**Date:** 2026-12-07
**Status:** in force

**Question:** The app cannot tell from the picture whether a video is a concert or a film. When should a video be looked up in MusicBrainz, and how should a matched concert be labelled in MP4 and MOV files? (#391, plan question Q4)
**Answer:** the owner decided on 7 December 2026: (1) A video is searched in MusicBrainz only when it already carries music tags (an artist and an album) or when the person marks it "Concert or music video" in the job options or the Metadata tab. Films are never searched in MusicBrainz by accident; videos the film catalogs could not find are not searched there either. (2) A matched concert is labelled "Music Video" (Apple media kind 6) in MP4 and MOV tags, so Apple's Music and TV apps list it with music videos under the artist; the person can change it in the Metadata tab. (2) was applied from the owner's principles (flexible, sensible default) and the owner may overrule it.
**Rules out:** searching every video that has no film match; labelling a matched concert as a movie by default; an unchangeable label.
**Where:** `src/catalog_lookup.py` and `src/library_metadata.py` (the music record); later packages of #391 wire the worker and the app.
**Supersedes:** nothing.

**Issue:** [#391](https://github.com/MeedyaSuite/MacRemuxHelper/issues/391)
