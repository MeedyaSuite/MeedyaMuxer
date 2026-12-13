# D-366 · Automatic chapter pictures will choose the first non-blank frame, preferably without text (planned for build 85)

**Date:** 2026-12-12
**Status:** in force

**Question:** An automatic chapter picture is the exact frame at the chapter's start, which can be black or a title card. Should the app instead look a short way into the chapter for the first frame that is not blank and has no text, and in which build?
**Answer:** Yes, in build 85 as its first job (owner, 12 December 2026, with the alternatives "add to build 84" and "keep the start frame"). Until then the start frame stays. The start frame is the fallback when no better frame is found.
**Rules out:** changing pictures a person chose or a file already holds; making a network request to judge a frame.
**Where:** not yet built; will change `src/chapter_pictures.py` (`first_frames`, `grab_frames`). GitHub #547.
**Refines:** [D-127](127-chapter-picture-rules-jpeg-only-size-limits-exact-frame-grabs-hdr-and-the-automatic-first-frame-setting.md).
**Supersedes:** none.
