# D-379 · The "Add a picture to each new chapter" tick box is remembered, on by default

**Date:** 2026-12-13
**Status:** in force

**Question:** Should the "Add a picture to each new chapter" tick box in Suggest Chapters stay as the person left it, or always start ticked?
**Answer:** It is remembered between sessions and is on the first time, applied from the principles (preferences become settings with the safe default; D-344 keeps the default ON); the owner may veto. It is stored under its own setting name (`SuggestChaptersAddPictures`), not inside the saved Suggest Chapters settings, so older saved settings stay readable. Reset to Defaults for the Suggest Chapters settings does not change it.
**Rules out:** a tick box that is always on when the sheet opens; adding the tick box to the saved settings value, which would make older saved settings unreadable.
**Where:** `src/SuggestChaptersSheet.swift` (`SuggestPicturesChoice`, `addPictures`), check in `tests/chapter_session_check.swift` (mode `suggest`); `docs/USER_GUIDE.md`.
**Refines:** D-344.
**Supersedes:** none.
