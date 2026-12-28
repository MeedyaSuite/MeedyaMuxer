# D-109 · Audio companions keep the speakers, or say why

**Date:** 2026-12-02
**Status:** in force

**Question:** When ALAC (Apple's lossless sound format) cannot keep the speakers of a track, what should the "companion" copy do? A companion is the extra copy of a track in a format Apple players can play, added next to the original. An ordinary 7.1 mix has eight speakers: front left and right, centre, low-frequency, two side surrounds and two rear surrounds. ALAC's only 8-channel layout is called "7.1 wide": an extra pair of speakers at the front and no rear pair. Apple's own ALAC encoders drop the rear channels. FLAC keeps true 7.1 in MP4. (#219)
**Answer:** the owner's choice, 2 December 2026. For MKV and MP4 output, add a FLAC companion with exactly the source's speaker layout and, immediately after it, an 8-channel ALAC companion marked 7.1 wide. For MOV output (which cannot hold FLAC), add only the ALAC companion marked 7.1 wide. Never mix down to fewer speakers unless the user chooses it. Show the outcome before running (which companions will be made and which speakers each keeps or loses). Name the encoder in the Run Log. The owner accepts that Apple players play the two side surrounds from the front for the wide ALAC: the decoder's rendering was checked, a real Apple speaker system was not. A setting called "When ALAC cannot hold the speakers" offers the other choices (for example: do not add an ALAC companion; mix down, only if the user picks it); its default is the choice above.
**Rules out:** silently mixing down; silently skipping the companion; dropping the rear speakers without saying so; making an ALAC companion whose speaker labels are wrong.
**Where:** not built yet. To be built in #219 after the Opus design of the audio companions. D-016 (a join keeps the speakers by default) is unchanged.
**Supersedes:** nothing.
**Refined by:** [D-517](517-an-alac-copy-that-only-renames-the-side-surrounds-is-made-when-the-option-is-ticked-with-a-note.md)

**Issue:** [#219](https://github.com/MeedyaSuite/MacRemuxHelper/issues/219)
