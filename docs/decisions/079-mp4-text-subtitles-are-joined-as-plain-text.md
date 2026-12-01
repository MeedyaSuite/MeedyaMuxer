# D-079 · MP4 text subtitles are joined as plain text, and the styling that is lost is named

**Date:** 2026-12-01
**Status:** in force

**Question:** how should a join carry the text subtitles (`mov_text`, also called `tx3g`) of MP4 and MOV clips (#48)?
**Answer:** applied from D-044 (keep every item of metadata) and D-032 (where an output cannot keep something, the user is told and agrees first), not asked. MKV cannot hold these subtitles as they are, and MKVToolNix, which does the joining, cannot carry them either. So they are converted to text for the join: the words, line breaks, bold, italic and underline are kept and checked cue by cue; fonts, sizes, colours, positions, highlights and links are not, and the join check names that loss and needs the user's approval, as it does for recording details. MP4 and MOV outputs turn the text back into MP4 text subtitles. Carrying the original samples unchanged was weighed and set aside: it would need a new way of joining that the current pipeline does not have.
**Rules out:** refusing every clip with MP4 text subtitles; dropping the styling without telling the user.
**Where:** `text_conversion_options`, `cues_in_section`, `verify_converted_text`, `has_mov_text` and `join_detail_losses` in `src/remux_helper.py`; tests `tests/test_text_subtitles_join.py`; the guide's Joining topic.
**Supersedes:** nothing.

**Issue:** [#48](https://github.com/MeedyaSuite/MacRemuxHelper/issues/48)
