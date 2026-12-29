# D-599 · The AAC encoder is chosen from the final layout after any mix-down, and octagonal joins the layouts Apple's encoder silences

**Date:** 2026-12-28
**Status:** in force

**Question:** A third review of D-595 found two more cases where Apple's AAC encoder (`aac_at`) still turned a speaker into silence while the job said it succeeded: (1) a 4.1 source (four speakers plus bass) that the Advanced workflow mixes down to 4.0 was tested against the list by its source layout only, so the 4.0 result went to Apple's encoder; (2) eight-speaker "octagonal" sound (no bass channel) was not on the list, and its back-centre speaker came out silent.
**Answer:** Fix both (owner's answer, 28 December 2026, GitHub #748). The layout is checked against the list again after any mix-down, so the encoder, sample format, rate check and layout renaming all follow the final layout. `octagonal` is added to the layouts Apple's encoder is not used for (and to the built-in encoder's layouts). Nothing else about D-595 changes.
**Rules out:** testing only the source layout; leaving octagonal to Apple's encoder.
**Where:** `src/engine/remux_helper.py` (`APPLE_AAC_LOSSY_LAYOUTS`, `NATIVE_AAC_LAYOUTS`, `LAYOUT_CHANNELS`, `companion_parameters`, the Run Log lines for the encoder used); `tests/test_aac_apple_lossy_layouts.py`; the User Guide; GitHub #748.
**Refines:** [D-595](595-apples-aac-encoder-is-not-used-for-quad-4-0-6-0-and-6-1-because-it-silences-speakers-there-the-built-in-encoder-makes-those-copies.md).
**Supersedes:** none.
