# D-349 · Chapter pictures and chapter parts keep their cosmetic rating, so the box is skipped for them too

**Date:** 2026-12-12
**Status:** in force

**Question:** D-347 skips the "Some chapter details would not be kept" box when every lost item is rated cosmetic. The app today rates "chapter pictures left out" and "chapter parts left out" (hidden or nested chapters) as cosmetic. Should those two still show the box?
**Answer:** "Keep today's ratings." Anything currently rated cosmetic skips the box, including chapter pictures and chapter parts. They stay listed in the Checks area. This corrects the wording of D-347, which listed pictures and nested chapters as items that still show the box: in the code they are rated cosmetic.
**Rules out:** raising the rating of chapter pictures or chapter parts to show the box; changing any rating without a new decision.
**Where:** `src/loss_items.py` ratings (`chapter-pictures`, `chapter-parts` cosmetic); `needsLossBox` in the chapter editor; build 84 package P15; GitHub #538.
**Refines:** [D-347](347-the-chapter-details-would-not-be-kept-box-is-skipped-when-only-cosmetic-items-are-lost.md).
**Supersedes:** none.
