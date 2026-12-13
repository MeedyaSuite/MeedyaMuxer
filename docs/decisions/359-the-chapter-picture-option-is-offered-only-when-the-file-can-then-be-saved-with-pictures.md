# D-359 · The chapter picture option is offered only when the file can then be saved with pictures

**Date:** 2026-12-12
**Status:** in force

**Question:** When is the 'Add a picture to each new chapter' option offered? In MP4, M4V and MOV, chapter pictures are saved all together or not at all: every chapter in the list must have one.
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. The option is offered only when the file can then be saved with pictures. That is so when the chapters already in the list all have pictures, or the list is empty, or Replace is chosen, or 'Give chapters without a picture the first frame' is on. Otherwise the option is greyed out and the reason is shown next to it.
**Rules out:** Adding pictures that the save would then drop; greying the option without giving the reason.
**Where:** Build 84. Plan S10 and P12; `chapter_save.add_automatic_pictures` for the all-or-none rule; the first-frame setting is D-127. GitHub #538.
**Refines:** [D-344](344-suggest-chapters-adds-a-picture-to-each-new-chapter-where-the-output-can-keep-it.md), [D-127](127-chapter-picture-rules-jpeg-only-size-limits-exact-frame-grabs-hdr-and-the-automatic-first-frame-setting.md).
**Supersedes:** none.
