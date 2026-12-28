# D-547 · DVD subtitles in MP4: keep the pictures and add text; in MOV: add text and keep the pictures beside the file

**Date:** 2026-12-24
**Status:** in force

**Question:** A test showed FFmpeg can copy DVD picture subtitles (VobSub) into MP4 as they are (tag 'mp4s', palette kept), but not into MOV. The assistant offered a setting with "read to text" as the default. The owner then asked what should happen for a disc saved as MOV. Owner's own words: "MP4: embed VOBSUB DVD Subtitles AND create text-based subtitles. MOV: Create text-based subtitles, and save VOBSUB Files as sidecar files (where possible, when creating text based subtitles/captions, retain colours and/or formatting, as with Bluray OCR process)".
**Answer:** For DVD picture subtitles: MP4 gets BOTH the original pictures (copied in as they are) AND text subtitles made by text recognition (OCR). MOV gets the text subtitles, and the picture subtitles are saved as separate files beside the film (VobSub .idx/.sub sidecar files). Wherever text subtitles are made, colours and formatting are kept where possible, as the Blu-ray text-recognition process already does. The choice follows D-518 (per-file or per-job override, then an app-wide Settings value, then the built-in default); the built-in default is the owner's answer above, and the setting lets the person choose text only, pictures only (MP4), or both. If text cannot be made at all (for example the reader tools are missing), the disc is saved as MKV and the app says so in one line (D-543). The same route applies to the Remuxing tab and the disc sheet. A real-disc test is still needed before this is called verified: cue count including the last cue, palette, and which players show the pictures.
**Rules out:** Refusing a DVD disc save to MP4 because of picture subtitles; dropping the picture originals in MP4; text without the picture originals in MP4; colours and formatting being thrown away when they can be kept.
**Where:** Not yet implemented; see the issue named below. Related #651. Plan: split BITMAP_SUBTITLE_CODECS (src/engine/remux_helper.py ~2204) into "are pictures" and "can be held as they are" (MP4: dvd_subtitle; MOV: none); disc job route at run_disc_save_job.
**Refines:** [D-543](543-dvd-picture-subtitles-in-mp4-or-mov-use-text-recognition-or-save-as-mkv-and-say-so.md): its "writing 'mp4s' picture subtitles" exclusion no longer stands for MP4; the rest of D-543 stands.
**Supersedes:** none.
**Related:** D-300, D-446, D-457, D-484, D-518.

**Issue:** [#704](https://github.com/MeedyaSuite/MeedyaMuxer/issues/704)
**Refined by:** D-554
