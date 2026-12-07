# D-240 · A generated edition is flat, has fresh IDs and explicit ends, leaves chapters out rather than disabling them, and is not made default

**Date:** 2026-12-07
**Status:** in force

**Question:** When the app builds an ordered chapter set, which shape does it write so that every player plays it the same way? (#392)
**Answer:** applied from measurements on 7 December 2026 (VLC 3.0.24 and FFmpeg 9.1 with a 60 second test file and MKVToolNix 104.0) and RFC 9559. (1) The set is flat (no nested chapters), because the RFC plays the innermost chapters and VLC plays the parent's whole range. (2) Every chapter has an explicit end, because VLC plays a chapter with no end for no time and the RFC requires an end. (3) Chapters that are not wanted are left out, never marked disabled, because VLC still plays a disabled chapter. (4) No range overlaps another unless the person duplicates a chapter on purpose, because an overlap plays twice. (5) The set and its chapters get fresh random non-zero 64-bit UIDs that match no UID in the file, including the UIDs that tags point at; the source UIDs are never reused so a tag aimed at a source chapter does not start applying to the copy. (6) The set is marked ordered, not hidden, and not default unless the person ticks "Play this edition by default" (off). Each chapter keeps all names and languages and the skip type of the chapter it came from, and has no segment UUID. (7) A WebM file is refused with the reason, because WebM does not keep the ordered flag.
**Rules out:** nested generated sets; a missing end; a disabled chapter standing in for a left-out one; reusing a source chapter's UID; making the new set the default without being asked.
**Where:** `src/edition_filter.py` (shape and ends), `src/chapters.py` (`used_uids` also lists the targets of tags).
**Supersedes:** nothing.

**Issue:** [#392](https://github.com/MeedyaSuite/MacRemuxHelper/issues/392)
