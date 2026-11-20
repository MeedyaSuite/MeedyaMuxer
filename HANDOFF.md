# Handoff

On `main` at `95014c7`, the working copy adds an optional crop-adjusted PGS track to MKV while keeping the original track. The prior MP4 sidecar workflow still passes. MKV accepted the matching crop and skipped an overlapping window. The original track packets matched, and FFmpeg decoding confirmed pixel identity, timing and translated positions across 60 cues. See the [project plan](PROJECT_PLAN.md).

Continue with target-player caption and fallback checks, VobSub and DVB-SUB repositioning, and teletext. This workstation’s FFmpeg has no teletext decoder. A teletext sample with a known page and a Video Station sample and client have been requested. Live TMDB and TheTVDB checks need credentials supplied locally. No publication or installation is pending without owner approval.
