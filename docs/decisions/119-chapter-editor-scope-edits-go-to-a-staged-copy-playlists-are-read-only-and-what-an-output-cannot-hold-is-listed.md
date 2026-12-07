# D-119 · Chapter editor scope: edits go to a staged copy, playlist chapter sets are read-only, and what an output cannot hold is a loss item

**Date:** 2026-12-02
**Status:** in force

**Question:** For the planned chapter editor, how are chapter edits saved without risking the only copy, what happens to chapter sets that are playlists, and what happens to chapter features an output format cannot hold? (#227, #228, #229)
**Answer:** applied from the owner's principles ("never lose the only good copy", "when unsure change nothing"), D-013, D-058 and D-113, not asked. (1) Chapter edits never write into the only copy of a file: they go to a staged copy in a hidden folder beside the file (a clone on APFS, a full copy elsewhere), the copy is checked, and it replaces the original by an atomic rename through the existing Save Changes route, with the original going to the Trash after the person agrees. If a full copy is needed and there is no room, the edit is refused with the amounts shown; it never falls back to editing in place. (2) Ordered chapters, segment links and chapter commands (chapter sets that are playlists, not bookmarks) are kept exactly but cannot be edited in this version, and the editor says so; editing them becomes a tracker issue. (3) What an output cannot hold becomes a loss item (D-113), never a silent drop: other chapter sets, sub-chapters, other-language names (unless a later measurement allows them in MP4 and MOV), hidden or disabled chapters, chapter IDs, and an end earlier than the next start. (4) Chapter times are exact: the app sends a frame number (or milliseconds for sound-only files) and the worker works out the time from the file's own packet timestamps. This record does not decide whether MP4 and MOV may hold several chapter languages; that waits for the measurement in package C0.
**Rules out:** editing a chapter list inside the only copy of a file; editing playlist chapter sets in this version; dropping an unsupported chapter feature without listing it; rounding a display time into a chapter time.
**Where:** not built yet (packages C0 to C8 of `docs/plans/chapter-editor-and-release-items.md`).
**Supersedes:** nothing.
**Superseded in part by:** [D-234](234-ordered-chapter-sets-become-editable-in-the-chapter-editor-and-a-chapter-set-has-an-editable-title.md) (ordered chapter sets become editable).

**Issue:** [#227](https://github.com/MeedyaSuite/MacRemuxHelper/issues/227)
