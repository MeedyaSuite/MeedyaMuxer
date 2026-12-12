# D-373 · Automatic chapter pictures also apply to in-place saves, a trimmed file's first chapter uses the cut start, and sound-only outputs are left out (applied from the principles)

**Date:** 2026-12-12
**Status:** in force

**Question:** Three details of D-370: (1) should saving chapter edits to a file in place also add the missing pictures when the setting is on; (2) for a trimmed file whose first chapter began before the kept part, which frame is its picture; (3) do M4A and MP3 outputs made from a film get automatic pictures?
**Answer:** Applied from the owner's principles ("same criteria", never lose the only good copy, change nothing the person did not ask for, flexibility), not asked; the owner may veto. (1) Yes: same rule everywhere, with the extra size (about 0.3 MB a picture) and time shown in the check before Save and the per-file switch turning it off; pictures a chapter already has are never changed. (2) The frame at the cut start (the first picture the new file shows), because the frame where the chapter began in the original is not in the new file. (3) Not in build 84: automatic pictures are made only for MP4, M4V and MOV video outputs; existing pictures are still carried as today. Also settled by the plan: the pictures are always taken from the SOURCE file, never from the new output; if any chapter's picture cannot be taken, none of the new pictures are added and the Run Log names the chapters (MP4 keeps pictures for every chapter or none, D-127); the check before the run only promises a count and size and decodes no frames.
**Rules out:** taking frames from the remuxed output; adding some pictures but not others in MP4, M4V or MOV; changing a picture a chapter already has.
**Where:** not yet built; `src/chapter_pictures.py`, `src/remux_helper.py`, `src/chapter_files.py`, `src/ChapterEditor.swift`; GitHub #551.
**Refines:** [D-370](370-chapter-pictures-are-made-automatically-for-an-input-files-chapters-setting-on-by-default-with-a-per-file-override-and-a-generate-button.md).
**Supersedes:** none.
