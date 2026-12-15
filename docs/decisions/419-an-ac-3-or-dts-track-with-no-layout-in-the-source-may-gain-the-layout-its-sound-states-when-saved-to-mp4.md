# D-419 · An AC-3, E-AC-3, DTS or Dolby TrueHD track with no layout in the source may gain the layout its sound states when saved to MP4

**Date:** 2026-12-15
**Status:** in force

**Question:** The Prince of Egypt remux stopped with "Track 27 changed its channel layout" and saved nothing but the IAMF copy. Two Dutch and Hebrew AC-3 tracks have six channels but no layout written in the MKV; the MP4 correctly reads "5.1(side)" from the sound. Should that stop the job?
**Answer:** Applied from the principles (never lose anything; do not refuse a good file over a name the source never stated). The check accepts a layout the source did not state, for AC-3, E-AC-3, DTS, TrueHD and MLP, when the channel count is unchanged. A layout the source did state, a different channel count, and other codecs are still refused. The packet-by-packet comparison still proves the sound is untouched.
**Rules out:** failing a whole job on a name the source never had; weakening the check for tracks whose source did name a layout.
**Where:** `verify_metadata` in `src/remux_helper.py`; `tests/test_container_faults.py` (`UnnamedCodedLayoutTests`).
**Refines:** none.
**Supersedes:** none.
