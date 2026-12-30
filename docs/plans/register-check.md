# Register check against the code and the instruction files (2 December 2026)

**Closed:** point-in-time check of 2 December 2026.

Done by the P39 sweep on `feature/audio-formats`. The shape check `tools/audit-checks/check_decisions_recorded.py` passes (91 decisions, D-091 highest, all indexed, none unpointed). For D-056 to D-090 every code name in a record's "Where" line was looked for in `src` and `tests`: all exist. That shows the places are real, not that each decision is still true; the points below are the ones a read of the records against the code and the guide turned up. Decision files were not edited, except for "Superseded in part by" notes on D-049 and D-090 (#197 fixes). This is a one-off record and is not kept up to date.

## Drift found

1. **D-090 against the code.** Settled by D-091 (3 December 2026 sweep): the Run Log names a moved first chapter only when it started more than 0.1 s in; D-090 carries "Superseded in part by: D-091".
2. **D-087 against D-049.** Settled: D-049 carries "Superseded in part by: D-087". D-087's own "Supersedes: nothing" line cannot be edited; the check passes because D-087 names D-049 in its question. D-049's "Where" line still says "not complete; see the plan in `docs/plans/`" (the plan is now `docs/plans/history/`; the code is `src/engine/picture_shapes.py`). That is known cosmetic drift, left because records are not edited.
3. **Status lines that disagree with their notes (known cosmetic drift, left as it is).** D-053 reads "in force" under a "Superseded by: D-054" note; D-012, D-058 and D-073 read "in force" under "Superseded in part by" notes (partial supersession keeps the record in force, so only D-053 is really out of line). D-054 already reads "superseded by D-055" and D-055 "superseded by D-060". The check does not read status lines against notes, and a status line is part of the record, which is never edited.
4. **Records that name moved files.** Many records and code comments name `docs/plans/exact-starts.md`, `hidden-pictures.md` and `metadata-and-formats.md`. These plans moved to `docs/plans/history/`. A one-line stub is left at each old path so none of those references is broken. `tests/test_triage_fixes.py` names `docs/plans/triage-fixes.md`, which moved without a stub (a comment only; the next change to that test should name `docs/plans/history/triage-fixes.md`).
5. **Open decisions still waiting.** D-084 (setting to re-compress open-group starts, #174), D-088 (end early or fill with silence, #179), D-056 (a chapter overlap that still stops, #126) and D-063 (multi-file muxing after the release, #144) are recorded and tracked; none is built. D-035 (adjacent sections of one file) waits on the owner.
6. **Nothing found** against D-056 to D-089 beyond the points above: the guide and the code agree with D-059 (bundled MKVToolNix, newer installed copy preferred), D-065 and D-077 (hidden lead-in without B-frames; Dolby Vision switched on), D-072 (HEVC re-compressed first in MP4 and MOV), D-078 (Dolby Vision mismatch refused), D-079, D-080, D-081, D-082, D-083, D-086, D-089. Not checked against running behaviour: only against the source, the guide and the tests' names.

## Instruction files

The repository has no `CLAUDE.md`, `.claude/CLAUDE.md` or `AGENTS.md` (not in this worktree, not in the main checkout), so there is no instruction file that restates or points at a decision, and nothing to realign. The owner's global rule says a project's decision register lives in `docs/decisions/` and that tool folders hold pointers only; this repository follows that. If an instruction file is added, it should point at `docs/decisions/README.md` and `docs/HANDOFF.md` and carry no copy of either.

## For the Opus check that follows

Read points 1 to 3 against the code and decide them; the rest are records of fact.
