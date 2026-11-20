# Handoff

On `main` at `d1d4e7b`, the working copy adds an optional crop-adjusted PGS track to MKV while keeping the original track. The prior MP4 sidecar workflow still passes. MKV accepted the matching crop and skipped an overlapping window. The original track packets matched, and FFmpeg decoding confirmed pixel identity, timing and translated positions across 60 cues. See the [project plan](PROJECT_PLAN.md).

The current local change also writes reviewed positioned ASS, puts sampled line colours in OCR draft SRT, and makes the CEA placement limit explicit. Generated VobSub and DVB-SUB fixtures passed reviewed MP4/TTML/ASS placement and colour checks. Vision failed in the test session with a CVPixelBuffer error, so reviewed text was supplied separately. Positioned ASS also passed MKV muxing with packet and header readback. Dynamic CEA positioning remains open.

Continue with target-player caption and fallback checks, VobSub and DVB-SUB repositioning, and teletext. This workstation’s FFmpeg has no teletext decoder. A teletext sample with a known page and a Video Station sample and client have been requested. Live TMDB and TheTVDB checks need credentials supplied locally. No publication or installation is pending without owner approval.
