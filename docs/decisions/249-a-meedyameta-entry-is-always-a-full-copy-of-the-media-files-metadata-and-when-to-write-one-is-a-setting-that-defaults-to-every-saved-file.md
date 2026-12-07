# D-249 · A .meedyameta entry is always a full copy of the media file's metadata, and when to write one is a setting that defaults to every saved file

**Date:** 2026-12-07
**Status:** in force

**Question:** What does a `.meedyameta` file hold, and when does MeedyaMuxer write one? (owner question Q2, and the owner's correction of 7 December 2026)
**Answer:** Owner decisions of 7 December 2026. (1) Content: an entry ALWAYS holds everything known about its media file that is not the sound and picture themselves: every tag, chapter set and chapter, picture, cover (still and animated, square and portrait), logo, booklet and other item, including what the media file also holds. Reason given by the owner: the file is then a complete, self-sufficient copy, so different formats sharing one base name (D-248) do not "fight" over it, because each entry holds its own full details. The planner's mode that wrote only what the output would lose is DROPPED. Items over a size limit (D-250) are listed in the entry's `omitted` list. (2) When: a Setting with three choices; the DEFAULT is "For every saved file"; the other two choices stay: "Only when the output cannot hold something" and "Only when I ask". Whatever the choice, what is written is the full copy.
**Rules out:** a partial sidecar holding only what a format would lose; writing a sidecar for every file with no way to turn it down; a "when" setting that changes what is written.
**Where:** `docs/specs/meedyameta.md` sections 1, 12 and 17.1 to 17.2; settings table 18.3; not built yet ([#410](https://github.com/MeedyaSuite/MacRemuxHelper/issues/410) writes it, [#413](https://github.com/MeedyaSuite/MacRemuxHelper/issues/413) the setting, [#415](https://github.com/MeedyaSuite/MacRemuxHelper/issues/415) completes the copy for every format).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
