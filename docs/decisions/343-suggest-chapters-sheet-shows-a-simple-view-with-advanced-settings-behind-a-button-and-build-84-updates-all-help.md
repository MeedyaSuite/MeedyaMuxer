# D-343 · Suggest Chapters shows a simple view with the tuning behind Advanced, and build 84 updates all in-app help

**Date:** 2026-12-11
**Status:** in force

**Question:** After first use of build 83 the owner found the progress message unreadable (raw program text), the "at least N seconds" and sensitivity settings not obvious to an average person, and asked that the chapter editor and everything else be covered in the in-app help. What should change?
**Answer:** (1) The progress line shows plain words only ("Looking at the pictures", time left, and so on), never raw program text; this is a fault fixed in build 84. (2) "Simple view + Advanced": visible are where the chapters go (with Keep/Replace), what to look for (scene changes, black pictures, silences, a chapter every N minutes, equal parts) and a three-step "How many chapters" choice (Fewer / Normal / More) that sets the sensitivity and the gaps; behind an Advanced button are the exact sensitivity, both "at least N seconds" gaps, silence level and length, black length and amount, lead-in, "About N chapters", "Show weaker suggestions" and the name pattern; Reset to Defaults stays. (3) Build 84 includes a thorough update of the in-app help and the guides (USER_GUIDE.md and the in-app help that reads it), including full coverage of the chapter editor, checked against what the app now does.
**Rules out:** showing raw job text to the person; removing any setting (they move, defaults unchanged); shipping build 84 with help that no longer matches the app.
**Where:** GitHub issue (see the build 84 plan); `docs/USER_GUIDE.md`, `src/SuggestChaptersSheet.swift`.
**Refines:** [D-268](268-every-suggestion-threshold-is-a-setting-with-a-conservative-default.md).
**Supersedes:** none.
