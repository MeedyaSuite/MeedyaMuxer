# D-543 · DVD picture subtitles and MP4 or MOV: use text recognition, or save as MKV and say so

**Date:** 2026-12-24
**Status:** in force

**Question:** DVD subtitles are small pictures. The disc sheet warns that an MP4 or MOV job will stop, yet Add to Queue still works. Owner's own words: "cant DVD subtitles run through OCR like Bluray does? though i'm sure ive seen DVD subtitles in MP4 before? If not, then save as MKV and say so..."
**Answer:** The disc sheet must not queue a job known to fail. Where the app's text recognition (OCR, which already handles dvd_subtitle as well as PGS and DVB; see D-300, D-446, D-457) can turn the picture subtitles into text subtitles for MP4/MOV, do that, with the usual note and with the picture originals kept beside the output where the format cannot hold them. Where it cannot, save that disc as MKV and say so in one line. The exact route is to be confirmed by the implementer after checking the code. The owner asked whether DVD picture subtitles can be stored in MP4 as they are: they can technically be written as an 'mp4s' track, but Apple players do not show them, so text recognition or MKV is used (owner, 24 December 2026).
**Rules out:** Queuing a disc job known to fail; writing 'mp4s' picture subtitles that Apple players do not show.
**Where:** Not yet implemented; see the issue named below. Related #651.
**Refines:** [D-484](484-the-save-from-a-disc-sheet-opens-from-the-file-menu-a-drop-or-open-with-and-adds-ordinary-queue-jobs.md), which still stand for everything else.
**Supersedes:** none.
**Related:** D-300, D-446, D-457.
**Refined by:** [D-547](547-dvd-subtitles-in-mp4-keep-the-pictures-and-add-text-in-mov-add-text-and-keep-the-pictures-beside-the-file.md) (MP4 keeps the picture subtitles too).

**Issue:** [#704](https://github.com/MeedyaSuite/MeedyaMuxer/issues/704)
