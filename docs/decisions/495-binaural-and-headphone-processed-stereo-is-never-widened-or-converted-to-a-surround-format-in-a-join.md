# D-495 · Binaural and headphone-processed stereo is never widened or converted to a surround format in a join

**Date:** 2026-12-21
**Status:** in force

**Question:** A stereo track that is binaural (sound made for headphones, with the 3D effect built into the two channels) or headphone-processed (such as a DTS headphone mix) could be widened to 5.1 and converted to Dolby Digital or DTS when joining with 5.1 clips. That spreads the headphone effect across speakers and destroys it, and the app did not say so (only the "Dolby Headphone" mark on lossy targets was refused). What should happen?
**Answer:** "Refuse widening it." Binaural and headphone-processed stereo is never upmixed or converted to a surround format in a join, in either speaker mode, with a plain reason. It can still be joined as stereo, or the person can choose another way to match the clips (converting the surround clips down).
**Rules out:** widening such a track with a loss to agree to; widening it in "Keep Speakers" mode; letting the Dolby Surround mark on a binaural-tagged track make the widening offerable; refusing on a title or file name alone (a name is a hint, D-316).
**Where:** `src/engine/remux_helper.py` (`join_headphone_kind`, the first check in `join_gate`, the lossless branch of the run); `tests/test_join_matrix_upmix.py` (`HeadphoneRefusalTests`); `docs/USER_GUIDE.md` (stereo that holds folded-in surround).
**Supersedes:** nothing.
**Related:** D-488, D-486, D-316, D-354.
