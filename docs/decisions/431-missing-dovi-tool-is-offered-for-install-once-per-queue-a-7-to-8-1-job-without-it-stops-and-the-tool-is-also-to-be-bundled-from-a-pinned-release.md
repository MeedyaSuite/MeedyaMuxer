# D-431 · Missing dovi_tool is offered for install once per queue; a 7 to 8.1 job without it stops; the tool is also to be bundled from a pinned release

**Date:** 2026-12-15
**Status:** in force; the pinned-release half waits on a real release in MeedyaSuite-tools

**Question:** What should happen when dovi_tool (the free program that rewrites Dolby Vision data) is missing?
**Answer:** Owner's choice, 15 December 2026: both. (1) The app offers to install it, for a queue too, asking only once per queue; a "no" is remembered for that queue. (2) A change from Dolby Vision 7 to 8.1 whose tool is missing stops and saves nothing, as D-429 says; other HDR conversions are still skipped with a note. (3) The tool is also put inside the app from a pinned, checksummed release; the pin stays a placeholder until MeedyaSuite-tools publishes one (D-426, #583). Current builds already copy it from Homebrew.
**Rules out:** installing without asking; asking again for every job in a queue; saving a file unconverted when the owner asked for 7 to 8.1.
**Where:** `ensure_hdr_tools_once` and the missing-tool check in `src/remux_helper.py`; `tests/test_hdr_tools_once.py`; the note in `src/MacRemuxHelperApp.swift`.
**Refines:** D-429 (the answer to its open question).
**Supersedes:** none.
