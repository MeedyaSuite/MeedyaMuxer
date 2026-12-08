# D-291 · A cut Opus join whose copy-unchanged MKVToolNix run fails stays refused, and the refusal names the clip and the cause

**Date:** 2026-12-08
**Status:** in force

**Question:** When a join cuts Opus sound partway through a clip and MKVToolNix, run in its copy-every-packet-unchanged mode, produces a file that fails the packet check, should the app fall back to FFmpeg or work around the fault?
**Answer:** applied from the owner's principles (never weaken a check; refusing is right while no route can make the file correctly), not asked. No. It stays refused and nothing is saved. Measured on 8 December 2026 with MKVToolNix 104: that mode rewrites the length of every sound packet that carries end padding, and FFmpeg's append of a cut Opus section failed its own check too. What changes is the wording: the progress line says "Trying FFmpeg stream copy." only when FFmpeg really will be tried, and the refusal names the cut clip(s), says why (video with delimiter or filler units forces the copy-unchanged mode, and MKVToolNix 104 gets the length of sound that ends partway through a packet wrong), and gives advice that was tested: start that clip at its beginning, or use clips without those units.
**Rules out:** allowing FFmpeg's append for cut Opus sections without a measured design; a `--sync` setting plus patching each block length back in the file to work around MKVToolNix's fault; any change to the checks or their tolerances; a progress line that names a route that will not be tried.
**Where:** `build_join` in `src/remux_helper.py`; `tests/test_opus_cuts.py` (`DelimiterTests`); `docs/USER_GUIDE.md` (Opus bullet under "Sound at join points").
**Supersedes:** none.
**Refines:** [D-286](286-a-join-whose-copy-unchanged-mkvtoolnix-run-misplaces-end-padded-sound-goes-to-the-ffmpeg-route-and-the-overlap-check-is-not-weakened.md).

**Issue:** [#454](https://github.com/MeedyaSuite/MacRemuxHelper/issues/454)
