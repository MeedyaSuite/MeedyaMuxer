# D-493 · An audio track in its container's usual format is titled without the format name, only when "Rename Audio Tracks" is on

**Date:** 2026-12-21
**Status:** in force

**Question:** Some containers have a usual ("native") audio format, such as AAC in MP4. Should a track in that format leave the format name out of its generated title (for example `English · 5.1 Surround` instead of `English · AAC 5.1 Surround`)? Which container and format pairs count, where does it apply, and do extra words such as "Downmix" stay?
**Answer:** Yes. Native pairs: AAC (any AAC profile) in MP4, M4V, M4A and MOV; Opus in WebM; Vorbis or Opus in Ogg. MKV and MKA have no native format, so the format is always named there. It applies only when the "Rename Audio Tracks" option writes the generated title (titles already in files are never rewritten, D-210). Words that are not the format stay: "Downmix", the two-channel kinds of D-316 (Binaural, Dolby Pro Logic and so on), "Auro-3D", roles such as "Commentary", and "Mono". Native stereo reads just `<Language>`; native 5.1 reads `<Language> · 5.1 Surround`. A track the app re-encodes into its container's native format counts as native too. Any other format keeps its name (AC-3 in MP4 stays `Dolby Digital 5.1 Surround`).
**Rules out:** naming the format in a native pair; dropping it in MKV; applying it to titles already in a file; dropping extra words with the format. Not changed: the hand-built titles of converted copies when no title option is chosen, subtitle titles, and call sites that do not know the output container (they keep the old wording).
**Where:** `src/engine/remux_helper.py` (`NATIVE_AUDIO_FORMATS`, `is_native_audio_format`, `auto_track_title`, the remux and `edit_mp4_titles` callers); tests `tests/test_native_audio_titles.py`; `docs/USER_GUIDE.md` (Track names).
**Supersedes:** nothing.
**Related:** D-210, D-316.
