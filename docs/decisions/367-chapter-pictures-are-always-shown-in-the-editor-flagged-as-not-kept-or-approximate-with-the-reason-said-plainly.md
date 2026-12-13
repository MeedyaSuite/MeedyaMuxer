# D-367 · Chapter pictures are always shown in the editor, flagged when not kept or approximate, with the reason said plainly

**Date:** 2026-12-12
**Status:** in force

**Question:** Suggest Chapters takes no picture when the output format cannot keep it (MKV) or the source is HDR that this FFmpeg cannot convert exactly, so the editor shows dashes and the person assumes pictures do not exist. Should it still take the frames so they are visible?
**Answer:** Yes, both (owner, 12 December 2026): the frames are taken and shown in the editor, flagged "not kept in MKV files" or "colours approximate", AND the editor says plainly why (not only a grey line on the sheet). Where the output keeps pictures (MP4, M4V, MOV, M4A) a picture is made for HDR sources too. A picture the output cannot keep is still a listed, agreed loss at save (D-113).
**Rules out:** dashes with no explanation; storing pictures a format cannot hold; showing approximate HDR colours as if exact.
**Where:** `src/chapter_suggest.py`, `src/chapter_pictures.py`, `src/SuggestChaptersSheet.swift`, `src/ChapterPictures.swift`; GitHub #548.
**Refines:** [D-344](344-suggest-chapters-adds-a-picture-to-each-new-chapter-where-the-output-can-keep-it.md); follows [D-127](127-chapter-picture-rules-jpeg-only-size-limits-exact-frame-grabs-hdr-and-the-automatic-first-frame-setting.md).
**Supersedes:** none.
