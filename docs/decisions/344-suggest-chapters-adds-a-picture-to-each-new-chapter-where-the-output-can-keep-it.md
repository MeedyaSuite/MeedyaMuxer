# D-344 · Suggest Chapters adds a picture to each new chapter where the output can keep it

**Date:** 2026-12-11
**Status:** in force

**Question:** Should chapters made by Suggest Chapters also get chapter pictures that are used when the file is saved?
**Answer:** Owner's words: "Automated chapter generation should also automatically add relevant chapter images that can be used for muxing exports". Yes. When chapters are added, each new chapter in a file with pictures gets the exact picture at its time (the existing frame grab, `--chapter-picture`, D-127; origin marked as automatic), stored as every chapter picture is (D-126). It is a setting on the sheet, "Add a picture to each new chapter", on by default where the output format keeps chapter pictures (MP4, M4A, M4B, MOV, MP3; MKV only when the D-251 setting is on), and unavailable with the reason shown where it cannot be kept (MKV by default, WebM, FLAC, Ogg) or the file has no pictures (sound-only). Existing chapters and their pictures are never touched. Picture work happens when Add is pressed, can be stopped, and is one Undo step with the chapters.
**Rules out:** adding pictures that the output would then drop with a warning; changing pictures on existing chapters; attaching the sheet's preview pictures themselves.
**Where:** `src/SuggestChaptersSheet.swift`, `src/chapter_pictures.py`; build 84; GitHub #538.
**Refines:** [D-264](264-suggested-chapters-are-a-proposed-list-nothing-changes-until-the-person-adds-them-and-nothing-reaches-the-file-until-save.md); follows [D-126](126-chapter-pictures-live-in-a-hidden-picture-track-in-mp4-and-mov-and-in-the-chapter-frames-of-mp3-and-are-not-stored-in-mkv.md) and [D-127](127-chapter-picture-rules-jpeg-only-size-limits-exact-frame-grabs-hdr-and-the-automatic-first-frame-setting.md).
**Supersedes:** none.
