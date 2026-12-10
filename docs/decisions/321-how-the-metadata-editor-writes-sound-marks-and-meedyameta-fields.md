# D-321 · How the Metadata editor writes sound marks and MeedyaMeta fields

**Date:** 2026-12-10
**Status:** in force

**Question:** Where are sound marks and MeedyaMeta fields written when the person edits them (D-317, D-318)?
**Answer:** Applied from the principles "never lose a value" and "never contradict the file" while building: (1) a sound mark is a whole-file tag only in MP4/MOV with one sound track; with several tracks it is a per-track marker; in MKV it is always a track tag `MeedyaMeta:<Name>`. (2) In an MKV with one sound track, changing a mark also removes the whole-file mark. (3) The AI mirror tags are written in MP4 under `com.apple.iTunes` (core does not state the domain; to be confirmed with core). (4) Changing a field updates every spelling in both tag domains. (5) Clearing an IMDb or TMDb ID removes it, including MKV's `IMDB`/`TMDB` tags, and does not add it to the former-IDs list. (6) An unrecognised value is shown as "Existing value" and only overwritten if the person changes it. (7) Rules spanning several fields (start before stop, stem number, genre) apply only when that group is being changed.
**Rules out:** writing a file-level mark that would label other tracks; writing empty tags; changing fields the person did not touch.
**Where:** build 81 (src/meedyameta_fields.py, the Metadata editor).
**Supersedes:** none.

**Issue:** [#504](https://github.com/MeedyaSuite/MeedyaMuxer/issues/504)
