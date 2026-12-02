# D-114 · MP4 and MOV keep track names, and a chroma location stated only by the MKV wrapper is written into the video's own setup data

**Date:** 2026-12-02
**Status:** in force

**Question:** The loss list named a track's name as lost for every titled track going to MP4 or MOV, and a chroma location (where the colour samples sit against the brightness samples) as lost whenever an MKV stated one. Were these real losses? (#217)
**Answer:** applied from D-046 and D-080 (write lost details back), not asked. Measured on generated files with FFmpeg 9.0.2: MP4 and MOV keep a track's name, as the handler name and as the `name` entry, so a name is never predicted as lost there and the check after the copy accepts both places. A chroma location is a loss only when the MKV wrapper's value differs from what the video itself states and it cannot be written back. When the HEVC or H.264 video states nothing and the wrapper states a value other than "left", the value is written into the video's own setup data (`hevc_metadata` or `h264_metadata` with `chroma_sample_loc_type`) and checked by the decoded pictures, the value read back and the setup data compared against the source passed through the same filter. A value the video states itself is never overwritten and stays a listed loss.
**Rules out:** listing a track name as lost in MP4 or MOV; listing a chroma location the video itself already states; overwriting a chroma location the video states.
**Where:** names and the prediction of the chroma location: `inventory.name_losses`, `predicted_inventory_loss` and `video_own_chroma` in `src/remux_helper.py` (P1-A, built). The write-back and its three checks: P1-B (not built yet; until then the chroma location is still listed when the wrapper and the video differ).
**Supersedes:** nothing.

**Issue:** [#217](https://github.com/MeedyaSuite/MacRemuxHelper/issues/217)
