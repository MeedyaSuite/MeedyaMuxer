# D-345 · Suggest Chapters never makes a chapter shorter than a shortest length at the start or end of a file

**Date:** 2026-12-12
**Status:** in force

**Question:** On a real episode the suggested first chapter was 1.5 s long: the fade-in from black at the start. The minimum gap (120 s) did not stop it, because the "start of the file" row is added after the gaps are applied, and a black run at the start puts its chapter on the first picture after the black. What should change?
**Answer:** The owner asked that the fade-in be joined with chapter 2 and left the fix to the build ("can this be fixed, or the default params be tweaked"). New setting "Shortest chapter at the start and end of the file", default 10 seconds (behind Advanced, D-343): a suggestion that would make the first chapter or the last chapter shorter than this is not offered, so the fade-in or fade-out is absorbed by the neighbouring chapter. The start-of-file row stays. It applies after all other rules, to scene, black, silence and every-N suggestions alike, and in sub-chapter mode it is measured from the parent's start and end. Existing chapters are never changed by it.
**Rules out:** shortening or removing a chapter that already exists; dropping a suggestion only because it is near another suggestion (the gap settings still do that); a hidden fixed number (it is a setting).
**Where:** `src/chapter_suggest.py` (`suggest`, DEFAULTS, `settings_from`), the Advanced section of the sheet; build 84; #538.
**Refines:** [D-268](268-every-suggestion-threshold-is-a-setting-with-a-conservative-default.md).
**Supersedes:** none.
