# D-316 · Two-channel sound is named by kind, and a MeedyaDL binaural tag earns a badge that says it comes from the tag

**Date:** 2026-12-10
**Status:** in force

**Question:** Can ordinary stereo, binaural and matrixed two-channel sound be told apart, and how is a MeedyaDL-tagged binaural file shown?
**Answer:** The owner chose: show it as "Binaural (tagged by MeedyaDL)" with a Binaural badge whose help text says it comes from the tag, not the sound. Applied from principles: one table names the kinds (stereo, Dolby Surround / Pro Logic, Dolby Headphone, DTS Lt/Rt, DTS headphone mix, DTS-UHD binaural, binaural, stereo fold-down, other matrix); each says where its evidence is (stated by the sound or box, tagged by the downloader, or named only); nothing is ever judged by listening to the sound; a join keeps a tag only when every part has it; converted copies carry the kind word in their track name and the Run Log says the in-sound marking is lost; a Dolby Headphone or Surround EX flagged track is never classed plain (it must not be replaced automatically).
**Rules out:** guessing binaural from the sound; showing a tag as if the sound stated it.
**Where:** build 81 (src/stereo_kind.py and Properties); the new issue.
**Supersedes:** none.

**Issue:** [#504](https://github.com/MeedyaSuite/MeedyaMuxer/issues/504)
