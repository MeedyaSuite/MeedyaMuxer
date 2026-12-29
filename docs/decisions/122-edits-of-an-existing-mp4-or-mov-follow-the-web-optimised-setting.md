# D-122 · Edits of an existing MP4, M4A or MOV follow the web-optimised setting, even when that means a full rewrite

**Date:** 2026-12-03
**Status:** in force

**Question:** When the person edits a file that already exists (chapters, Metadata Save Changes, track titles), should the saved file keep the layout it had, or follow the setting "Make MP4 and MOV files web-optimised" (index in front of the media data, so a player can start at once over a network)? (#265) This narrows D-116, which said edits of an existing file keep their layout.
**Answer:** the setting decides. Owner decision of 3 December 2026. With the setting on (it is on by default), every saved edit of an MP4, M4A, M4V or MOV leaves a web-optimised file, including when that means rewriting the whole file once. The rewrite always goes to a staged copy beside the file, after a room check, with the same checks as for new files (every packet compared with the original), and the original is replaced only after that. If there is no room, or the file cannot be rewritten, the file keeps its layout and the Run Log says why; the save does not fail for that. A file that already is fast start is not rewritten again. With the setting off, edits keep the layout exactly as before: a fast-start file stays fast start where the index edit itself allows, and any other layout is left alone. A fragmented file is still refused for chapter edits and left alone by the others. The 256 KB reserve (16 KB for sound-only files) is kept.
**Rules out:** keeping a tail-index file's layout when the setting is on; failing a save only because there is no room for the optional rewrite; a separate question to the person about layout at save time; writing the rewrite into the only copy of a file.
**Where:** `src/chapter_save.py` (`stage_quicktime`), `src/remux_helper.py` (`save_metadata_editor`, `layout_step`, `edit_mp4_titles`), `src/web_optimised.py` (`optimise`), tests in `tests/test_web_optimised_edits.py`.
**Supersedes:** nothing.

**Refined by:** D-596 (the explicit Fix streaming layout action ignores the web-optimised setting)

**Issue:** [#265](https://github.com/MeedyaSuite/MacRemuxHelper/issues/265)
