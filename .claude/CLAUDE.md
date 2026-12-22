# MeedyaMuxer: project instructions (pointers only)

The decisions live in `docs/decisions/` (one file per decision, index in `docs/decisions/README.md`). This file points to them and restates nothing. Search the register before asking the owner anything.

Standing rules for this repository, set by the owner on 10 December 2026:

- **MeedyaMuxer is the proof of concept for the larger MeedyaSuite products.** Learnings, notes and wishlist items are copied regularly to the other relevant projects' plans, notes and GitHub issues, linking back here (D-306).
- **Encoding, decoding and conversion logic is built once, centrally, in MeedyaSuite-core where possible**, and the apps use that implementation instead of duplicating it (D-307).
- **The Plus FFmpeg has every component (licence-restricted ones too) and ALL tests run against it, so nothing skips for a missing component** (D-499).
- **Every build also makes a private "MeedyaMuxer Plus" copy** (with the encoders that may not be distributed), in `build/release/MeedyaMuxerPlus/`; only the latest is kept and it is never published (D-333).
- **Dependency and security updates arrive as ONE grouped pull request per target, so they cannot race each other at merge time** (D-406); this is also a system-level rule in the owner's global instructions.
- **Work blocked by a missing decoder or encoder, or by a licence or patent, is tagged** `blocked: no decoder or encoder` / `blocked: licence or patent` in GitHub, in this and every sibling project (D-308).

Earlier standing decisions that govern daily work: build approvals and release channels (D-134, D-175, D-303), the question rules (D-215, D-305), no unlicensed codec code (D-117), the next free decision number is the next number in `docs/decisions/README.md`.

Handoff: `docs/HANDOFF.md`. Plans: `docs/plans/`. Tracker: GitHub issues on MeedyaSuite/MeedyaMuxer.
