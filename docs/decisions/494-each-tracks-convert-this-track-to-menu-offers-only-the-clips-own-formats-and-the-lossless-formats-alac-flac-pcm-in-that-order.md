# D-494 · Each track's "Convert this track to…" menu offers only the clips' own formats and the lossless formats ALAC, FLAC, PCM, in that order

**Date:** 2026-12-21
**Status:** in force

**Question:** The per-track "Convert this track to…" menu (stage 7 of D-488's plan) lets the person choose a format for each audio track that differs between clips. Which formats should each track's menu offer: only the formats the clips already use plus the lossless ones, or any format FFmpeg can make (for example making everything AAC when the clips are Dolby and DTS)?
**Answer:** "Only formats from the clips (our aim is still minimal reconversion as this is primarily a remuxing/joining app) and ALAC, FLAC and PCM as lossless formats (this order for lossless formats)." So each track's menu lists the formats of the clips for that track, plus the lossless formats in the order ALAC, FLAC, PCM, each only where the format gate (D-485, D-486, D-489) and the container rules allow it. No other formats. The lossless choices in the whole-join box follow the same order.
**Rules out:** offering a format that no clip has for that track (for example AAC or Dolby Digital when every clip is something else); listing the lossless formats in another order (PCM first); recommending any lossless format ahead of the longest clip's own format (D-492 still decides the pre-selection).
**Where:** `src/engine/remux_helper.py` (`check_join_clips`: lossless options now FLAC before PCM; ALAC is offered as a match of a clip's own ALAC and still has no stand-alone lossless choice, which comes with the per-track menu); `tests/test_join_matrix_upmix.py` (order); `docs/plans/join-audio-match.md` (stage 5 and 7).
**Supersedes:** nothing.
**Related:** D-487, D-492, D-485.
