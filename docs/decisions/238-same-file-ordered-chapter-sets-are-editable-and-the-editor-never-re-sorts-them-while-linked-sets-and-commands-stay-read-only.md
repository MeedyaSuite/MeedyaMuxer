# D-238 · Same-file ordered chapter sets are editable and the editor never re-sorts them; linked sets and chapter commands stay read-only

**Date:** 2026-12-07
**Status:** in force

**Question:** D-234 made ordered chapter sets editable, but an ordered set plays its chapters in the order stored, not in time order, and some ordered sets pull in other files. Which ordered sets does the editor open for editing, and what does it do to their order? (#392)
**Answer:** applied from D-234, the Matroska rules (RFC 9559, section 20.1.3: an ordered set plays its chapters in stored order) and the principle "never lose the only good copy". (1) An ordered set whose chapters all come from the same file (no segment link, no chapter track, no chapter command) is editable. (2) A set with segment links, chapter tracks or chapter commands stays read-only and is written back byte for byte, as D-119 says; #230 stays open for it. (3) In an ordered set the stored order is the play order, so the editor never sorts it by time, a duplicate of an ordered set stays ordered, and Move Up and Move Down are offered for its chapters. Simple (not ordered) sets still stay in time order (#250). (4) An ordered set is checked with its own rules (every playing chapter has an end, no end before its start, nothing past the end of the file; overlap, zero length, nesting, a disabled chapter and a parent with an end are warnings), not the simple-chapter rules "same start" and "overlaps the next".
**Rules out:** sorting an ordered set by start time, which would silently change what plays; opening a set that links to other files or carries chapter commands for editing before #230 is decided; checking an ordered set with the simple-chapter rules.
**Where:** `src/ordered_editions.py` (the engine and its checks, built); the editor and `src/chapters.py` read-only rule follow in the next work package of #392.
**Supersedes:** nothing. It carries out the earlier decision on ordered sets and does not replace it.

**Issue:** [#392](https://github.com/MeedyaSuite/MacRemuxHelper/issues/392)
