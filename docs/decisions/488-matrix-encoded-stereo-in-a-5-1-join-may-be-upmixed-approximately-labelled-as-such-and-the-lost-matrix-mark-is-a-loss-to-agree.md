# D-488 · Matrix-encoded stereo in a 5.1 join may be upmixed approximately, labelled as such, and the lost matrix mark is a loss to agree

**Date:** 2026-12-20
**Status:** in force

**Question:** A stereo track marked as matrix-encoded (surround folded into two channels, Dolby Surround style) in a join with a 5.1 file: MeedyaMuxer has no true Pro Logic decoder (that is a licensed Dolby product), only FFmpeg's approximate upmix. In a test it put centre sound equally in left, centre and right. May it offer that approximate upmix?
**Answer:** Allow it, labelled "Approximate surround upmix (not Dolby Pro Logic)", with one line saying the surround channels are estimated. The matrix mark cannot be kept in a 5.1 track, so its loss is listed as a loss the person must agree to (D-113). "Keep speakers" stays the default (D-016).
**Rules out:** calling the upmix Dolby Pro Logic, Pro Logic II or Neo:6; shipping a licensed matrix decoder (D-308); treating the upmix as lossless; converting the long 5.1 clip down to matrix stereo as a recommendation.
**Where:** plan `docs/plans/join-audio-match.md`, stage 5; issue #661 (not built yet).
**Supersedes:** nothing.
**Related:** D-016, D-044, D-113, D-308, D-485, D-486.

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
