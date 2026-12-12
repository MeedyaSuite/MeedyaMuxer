# D-357 · How many chapters has three presets, Fewer, Normal and More, with Custom when the values match none

**Date:** 2026-12-12
**Status:** in force

**Question:** Under 'How many chapters' on the Suggest Chapters sheet, what do Fewer, Normal and More set? In plain words: 'sensitivity' is how strongly a change in picture or sound must stand out before it counts as a chapter; the 'gaps' are the shortest times allowed between two suggested chapters, one for pictures and one for sound.
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. Fewer sets sensitivity 0.55, picture gap 300 seconds and sound gap 60 seconds. Normal sets today's defaults: 0.40, 120 seconds and 30 seconds. More sets 0.30, 60 seconds and 15 seconds. When the three values match none of these, the choice shows Custom. Reset to Defaults selects Normal. The choice is worked out from the three values; it is not a new saved setting.
**Rules out:** A new saved setting for the choice; changing the Normal defaults.
**Where:** Build 84. Plan P11 (`SuggestRules.howMany(settings)` and `apply(_:to:)` in `src/SuggestChaptersSheet.swift`). GitHub #538.
**Refines:** [D-343](343-suggest-chapters-sheet-shows-a-simple-view-with-advanced-settings-behind-a-button-and-build-84-updates-all-help.md).
**Supersedes:** none.
