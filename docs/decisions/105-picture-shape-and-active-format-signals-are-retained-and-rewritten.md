# D-105 · Picture shape and active-format signals (AFD and similar) are retained, and re-written after conversions that drop them

**Date:** 2026-12-02
**Status:** in force

**Question:** What happens to an Active Format Description (AFD) or similar signal inside a video stream when a file is converted? (owner's rule, 2 December 2026)
**Answer:** the owner's rule, in their words in plain form: any embedded AFD or similar picture shape, aspect ratio or active picture area flag inside a video stream must be retained. If a conversion, re-encode or transcode (MeedyaConverter, MeedyaDL, MeedyaMuxer) does not retain it, the app tries to write it back into the output stream afterwards, in the same way as CEA captions and Dolby audio flags (DRC, normalisation) are put back. If it cannot, it tells the user. AFD describes the active picture area inside the coded frame. It is related to, but not the same as, the coded aspect ratio (set per sequence in the setup data) or the container's aspect field.
**Rules out:** dropping such a signal quietly in a conversion.
**Where:** not yet verified. Which paths already keep AFD is not asserted until the Opus analysis of in-stream shape signalling lands. See the tracker issue for the work. Related: D-073, D-087, D-089.
**Supersedes:** nothing.

**Issue:** see the tracker issue "Retain and re-write AFD and in-stream shape signals (owner rule, 2 December 2026)".
