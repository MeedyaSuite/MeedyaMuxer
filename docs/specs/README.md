# Specifications held here for now

This folder holds the **draft** of a format that is shared by every MeedyaSuite app. It is here only until it is
handed over to its intended home (decision D-261).

| File | What it is |
|---|---|
| [meedyameta.md](meedyameta.md) | the `.meedyameta` sidecar file, schema version 1.0: the normative text |
| [meedyameta.schema.json](meedyameta.schema.json) | its JSON Schema (draft 2020-12), the shape only |
| [../../tests/vectors/meedyameta/](../../tests/vectors/meedyameta/index.json) | the shared test vectors, made by `make_vectors.py` and checked by `tools/check_meedyameta_vectors.py` |

## Intended home: MeedyaSuite-specs

The normative specification belongs in the **MeedyaSuite-specs** repository (`MeedyaSuite/MeedyaSuite-specs` on
GitHub, private). It exists on GitHub; the folder of that name on this machine is empty and must be cloned first.
Its `main` already holds the suite's decision register, the safe-file-writing standard and the Matroska framework
(capability registry, advanced presentation matrix).

**Not done yet.** Nothing has been copied to MeedyaSuite-specs. What must be handed over (tracked in
[#407](https://github.com/MeedyaSuite/MacRemuxHelper/issues/407) and in the handoff issue MeedyaSuite-specs#15):

1. On a new branch there: `standards/meedyameta/MEEDYAMETA.md` (from `meedyameta.md`),
   `standards/meedyameta/meedyameta-1.0.schema.json`, `standards/meedyameta/examples/` (the `valid/` vectors), and
   `standards/meedyameta/conformance/` (the whole vector folder with `index.json` and its generator).
2. A decision in the specs register recording the format and its home, pointing back to MeedyaMuxer's D-248 to
   D-263 for the owner's answers of 7 December 2026.
3. A short link from the draft `CROSS-APP-MEDIA-CONTRACT.md` (draft pull request #4 there), whose paragraph "MeedyaMeta
   should use a versioned manifest plus bounded binary storage/references" this format fulfils.
4. The question for that repository: do shared test vectors count as "specification data" under its D-001? If not,
   the vectors move to MeedyaSuite-core and the specification links to them.
5. The pull request and its merge wait for the owner.

After the hand-over, this folder keeps only a commit-pinned copy of the schema and vectors (the specs DISTRIBUTION
policy) and a pointer to the specs commit; MeedyaMuxer then never changes the rules on its own.
