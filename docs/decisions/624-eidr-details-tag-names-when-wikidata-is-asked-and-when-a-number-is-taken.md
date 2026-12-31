# D-624 · EIDR details: tag names, when Wikidata is asked, and when a number is taken

**Date:** 2026-12-31
**Status:** in force
**Superseded in part by:** D-626 (when an old number is dropped, and what a dropped number means), D-627 (the default no longer drops it).
**Question:** not put to the owner. These are NOT the owner's own choices: the assistant settled them from earlier decisions and the owner's principles while building D-623, and the owner may change any of them.
**Answer:**
- Tags: MP4 and MOV `MeedyaMeta:EIDRId` and `MeedyaMeta:EIDRFormerIds`; MKV `EIDR` (not in the Matroska specification); `.nfo` `<uniqueid type="eidr">`, never the default. The value is the full upper-case `10.5240/...` form.
- The Wikidata tick is on by default (as for MusicBrainz, D-217, D-243) and nothing is sent with it off.
- A typed number, or one already in the file, is not replaced. A changed catalog ID drops the old number and looks it up again. A number the person cleared stays cleared.
- A number is taken only when exactly one Wikidata item of the right kind states exactly one valid number.
- Episodes hold the episode's own number; series and season numbers are not stored.
**Rules out:** guessing between several numbers; using a series number for an episode.
**Supersedes:** none.
**Where:** `src/engine/eidr.py`, `fill_eidr` in `src/engine/remux_helper.py`.
**Issue:** #788
