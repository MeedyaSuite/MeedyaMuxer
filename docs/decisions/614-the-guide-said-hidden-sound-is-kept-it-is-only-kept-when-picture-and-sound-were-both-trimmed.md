# D-614 · The guide said hidden sound is kept; it is only kept when picture and sound were both trimmed

**Date:** 2026-12-28
**Status:** in force

**Question:** An Opus reviewer measured 8-second files (same for uncompressed, AAC and AC-3 sound, and with Keep uncompressed on) and found that the guide's "Sound an editor trimmed" paragraph, and D-613's "Guide" bullet, were partly false. They said the app does not remove hidden sound and that storing trimmed 24-bit sound uncompressed means nothing hidden is lost. What should the guide say?
**Answer:** Say only what was measured (this is a text fix; build 111 behaved the same, so it is not a regression):
- Picture and sound both trimmed: an MP4 or MOV keeps all of it, and the hidden part stays hidden. An MKV is refused with a clear reason, because pictures are hidden.
- Only the sound trimmed: the new file keeps the part that plays. An end cut leaves only the playing part (4.01 s of 8 s). A start cut in an MP4 or MOV keeps about a second extra that stays hidden; an MKV keeps only what plays.
- With "move the original to the Trash" or "replace the original", the hidden sound survives only in the Trash copy.
- No Run Log line says any of this was left out, and the line "edit lists … are only kept with the sound left as it is" does not mean the hidden sound is kept; the guide now says so. A notice is still to be built (issue #756).
- Advice in the guide: keep the original if you may want the sound back, and do not share a file as it is if you cut out something private.

**Small points left, tracked in issue #757:** (1) some Python wording ("not enough values to unpack", "could not convert string to float", "maximum recursion depth", utf-8 codec text, file paths in a ValueError) can still reach the person through `stored_failure_words` when the last join step fails (the join is kept); (2) part of the last step (`deep_pcm_edit_lists_block`, the first probe, the layout check) is outside the `try`, so an injected TypeError there ends the join with exit 1 and no file; (3) float track order changed from build 111 (stereo float now sorts ahead of 5.1 AC-3 even with Keep uncompressed and even when the float track is a commentary; a float track listed first stays ahead of FLAC and 24-bit; default and forced flags are unaffected), and D-613 did not say so.
**Rules out:** telling people the app does not remove hidden sound; saying storing 24-bit sound uncompressed protects hidden sound; reading the "edit lists are only kept" line as a promise about hidden sound.
**Where:** the "Sound an editor trimmed" paragraph and the edit-list bullet of `docs/USER_GUIDE.md` (text only; no code changed).
**Refines:** D-613, D-612.
**Supersedes:** none.

**Issue:** [#756](https://github.com/MeedyaSuite/MeedyaMuxer/issues/756), [#739](https://github.com/MeedyaSuite/MeedyaMuxer/issues/739), [#753](https://github.com/MeedyaSuite/MeedyaMuxer/issues/753), [#757](https://github.com/MeedyaSuite/MeedyaMuxer/issues/757)
